"""
sync_history.py  v2 - MT5取引履歴をhistory.csvに追記してgit push

Usage:
    python sync_history.py [--days 14] [--no-push]
    python sync_history.py --broker axiory [--days 14]

動作フロー:
    1. 有効な全ブローカーに順次接続
    2. 直近N日のクローズ済みポジションを取得
    3. optimizer/history.csv に追記（ticket重複除外）
    4. add -> commit -> pull --rebase --autostash -> push
       (unstaged changes を先に commit してから rebase することで競合を回避。
        stash/pull/pop を別コマンドに分けると、その間に稼働中デーモンが
        heartbeat.json 等を書き込んでrebaseが失敗するレースが発生するため、
        --autostash で1コマンドに統合し、さらに失敗時は数回リトライする)

IPC注意: ブローカー間は mt5.shutdown() で都度切断してから次に接続する。
"""

import sys, os, argparse, subprocess, time
from pathlib import Path
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    import MetaTrader5 as mt5
    import pandas as pd
except ImportError as e:
    print(f'[ERROR] 必須パッケージ未インストール: {e}')
    sys.exit(1)

from broker_utils import connect_mt5, disconnect_mt5
from broker_config import BROKERS

# ── パス定数 ──────────────────────────────────────────────────────────
BASE_DIR    = Path(r'C:\Users\Administrator\fx_bot')
HISTORY_CSV = BASE_DIR / 'optimizer' / 'history.csv'
LOG_DIR     = BASE_DIR / 'logs'
JST         = timezone(timedelta(hours=9))
UTC         = timezone.utc

GATE_LOG_CSV      = BASE_DIR / 'optimizer' / 'grid_gate_log.csv'
SNAPSHOT_CSV      = BASE_DIR / 'optimizer' / 'account_snapshot.csv'   # account_snapshot.py(1h毎)が追記
HEARTBEAT_JSON    = BASE_DIR / 'vps' / 'heartbeat.json'   # daily_gate.pyの死活監視用に同期
MR_AC_STATE_FILE  = BASE_DIR / 'vps' / 'mr_monitor_state_AUDCAD_oanda_live.json'  # MR_AC stage/DD監視用
SHK_STATE_FILE    = BASE_DIR / 'vps' / 'shock_monitor_state_USDJPY_oanda_live.json'  # SHK_UJ hard_stop監視用

COL_ORDER = [
    'ticket', 'open_time', 'close_time', 'type', 'lots',
    'symbol', 'open_price', 'sl', 'tp', 'close_price',
    'profit', 'magic', 'comment', 'broker',
]

# 既存(broker列なし)行に補完するブローカー値。実口座go-live(2026-06-24)前の
# 全行はdemo。axiory/exnessの厳密区別はevaluate上不要(live/demoの二分で足りる)。
LEGACY_BROKER = 'legacy_demo'


# ── MT5履歴取得（connect_mt5()済みの状態で呼ぶこと） ──────────────────
def _fetch_history(days: int, broker: str) -> list[dict]:
    from_dt = datetime.now(tz=UTC) - timedelta(days=days)
    to_dt   = datetime.now(tz=UTC)

    deals = mt5.history_deals_get(from_dt, to_dt)
    if deals is None:
        print(f'  [WARN] history_deals_get失敗: {mt5.last_error()}')
        return []

    # position_id -> エントリーdeal
    entry_map: dict[int, object] = {}
    for d in deals:
        if d.entry == mt5.DEAL_ENTRY_IN:
            entry_map[d.position_id] = d

    # position_id -> 最初のorder (SL/TP取得用)
    orders = mt5.history_orders_get(from_dt, to_dt)
    order_map: dict[int, object] = {}
    if orders:
        for o in orders:
            if o.position_id not in order_map:
                order_map[o.position_id] = o

    rows = []
    for d in deals:
        if d.entry != mt5.DEAL_ENTRY_OUT:
            continue

        pos_id  = d.position_id
        entry_d = entry_map.get(pos_id)
        order   = order_map.get(pos_id)

        open_time  = (datetime.fromtimestamp(entry_d.time, tz=UTC)
                      .strftime('%Y.%m.%d %H:%M:%S') if entry_d else '')
        open_price = entry_d.price if entry_d else d.price

        if entry_d:
            is_buy = (entry_d.type == mt5.DEAL_TYPE_BUY)
        else:
            is_buy = (d.type == mt5.DEAL_TYPE_SELL)

        rows.append({
            'ticket':      int(pos_id),
            'open_time':   open_time,
            'close_time':  datetime.fromtimestamp(d.time, tz=UTC)
                           .strftime('%Y.%m.%d %H:%M:%S'),
            'type':        'buy' if is_buy else 'sell',
            'lots':        float(d.volume),
            'symbol':      d.symbol,
            'open_price':  float(open_price),
            'sl':          float(order.sl) if order else 0.0,
            'tp':          float(order.tp) if order else 0.0,
            'close_price': float(d.price),
            'profit':      float(d.profit),
            'magic':       int(d.magic),
            'comment':     d.comment,
            'broker':      broker,
        })

    return rows


# ── 全ブローカー収集 ──────────────────────────────────────────────────
def collect_all(days: int, only_broker: str | None = None) -> pd.DataFrame:
    all_rows: list[dict] = []

    targets = (
        {only_broker: BROKERS[only_broker]}
        if only_broker
        else BROKERS
    )

    for broker, cfg in targets.items():
        if not cfg.get('enabled', False):
            print(f'[{broker}] SKIP (disabled)')
            continue

        print(f'[{broker}] 接続中...')
        if not connect_mt5(broker):
            print(f'[{broker}] ERROR: MT5接続失敗')
            continue

        try:
            rows = _fetch_history(days, broker)
            print(f'[{broker}] {len(rows)}件取得')
            all_rows.extend(rows)
        except Exception as e:
            print(f'[{broker}] ERROR: {e}')
        finally:
            disconnect_mt5()

    if not all_rows:
        return pd.DataFrame(columns=COL_ORDER)

    return pd.DataFrame(all_rows, columns=COL_ORDER)


# ── history.csv マージ ────────────────────────────────────────────────
def merge_with_csv(df_new: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """既存CSVとマージ。重複(broker,ticket)はdf_newを優先。追加件数を返す。

    ブローカー間でMT5 ticket採番が独立し衝突しうるため、重複排除キーは
    (broker, ticket) とする。broker列を持たない旧CSVはLEGACY_BROKERで補完。
    """
    if HISTORY_CSV.exists() and HISTORY_CSV.stat().st_size > 0:
        df_old = pd.read_csv(HISTORY_CSV,
                             dtype={'ticket': 'Int64', 'magic': 'Int64'})
        if 'broker' not in df_old.columns:
            df_old['broker'] = LEGACY_BROKER
        df_old['broker'] = df_old['broker'].fillna(LEGACY_BROKER)
        before = len(df_old.drop_duplicates(subset=['broker', 'ticket']))
        df_merged = pd.concat([df_old, df_new], ignore_index=True)
    else:
        before = 0
        df_merged = df_new.copy()

    df_merged['ticket'] = df_merged['ticket'].astype('Int64')
    df_merged['broker'] = df_merged['broker'].fillna(LEGACY_BROKER)
    df_merged = (df_merged
                 .drop_duplicates(subset=['broker', 'ticket'], keep='last')
                 .sort_values('close_time')
                 .reset_index(drop=True))
    # 列順を固定（broker列を末尾に保証）
    df_merged = df_merged.reindex(columns=COL_ORDER)

    added = len(df_merged) - before
    return df_merged, added


# ── git push ──────────────────────────────────────────────────────────
def git_push(added: int) -> bool:
    """
    処理順: add -> commit -> pull --rebase --autostash -> push
    pull --rebase を先にすると unstaged changes で失敗するため、
    先に add/commit を済ませてからリベースする。

    stash / pull --rebase / stash pop を別々の subprocess 呼び出しに分けると、
    その間に稼働中デーモン(grid_monitor等)がheartbeat.json等の追跡済み
    ファイルを書き込み、2回目の「unstaged changes」でrebaseが失敗する
    レースコンディションが発生し得る(2026-11-30に実際に発生)。
    --autostash は stash/rebase/popを単一のgitコマンド内で行うためこの
    レースウィンドウを大幅に縮小できる。それでも失敗した場合に備え、
    数回リトライする。
    """
    repo  = str(BASE_DIR)
    today = datetime.now(JST).strftime('%Y-%m-%d')
    MAX_PULL_RETRIES = 3

    def run(cmd: list[str]):
        try:
            return subprocess.run(
                cmd, capture_output=True, text=True,
                encoding='utf-8', errors='replace',
                timeout=120,
            )
        except subprocess.TimeoutExpired:
            print(f'[git] ERROR timeout(120s): {" ".join(cmd)}')
            # TimeoutExpired の場合は returncode=1 相当のダミーを返す
            class _T:
                returncode = 1
                stderr = 'timeout'
                stdout = ''
            return _T()

    # Step 1: git add (history.csv は必須、grid_gate_log/account_snapshot/heartbeat は存在すれば相乗り)
    r = run(['git', '-C', repo, 'add', 'optimizer/history.csv'])
    if r.returncode != 0:
        print(f'[git] ERROR add: {r.stderr.strip()}')
        return False
    print('[git] OK   add optimizer/history.csv')

    for extra in (GATE_LOG_CSV, SNAPSHOT_CSV, HEARTBEAT_JSON, MR_AC_STATE_FILE, SHK_STATE_FILE):
        if extra.exists():
            rel = str(extra.relative_to(BASE_DIR)).replace('\\', '/')
            r = run(['git', '-C', repo, 'add', rel])
            if r.returncode == 0:
                print(f'[git] OK   add {rel}')
            else:
                print(f'[git] WARN add {extra.name}: {r.stderr.strip()}')

    # Step 2: 変更がなければスキップ
    r = run(['git', '-C', repo, 'diff', '--cached', '--quiet'])
    if r.returncode == 0:
        print('[git] OK   nothing to commit, skip push')
        return True

    # Step 3: git commit
    msg = f'data: sync history {today} (+{added} trades)'
    r = run(['git', '-C', repo, 'commit', '-m', msg])
    if r.returncode != 0:
        print(f'[git] ERROR commit: {r.stderr.strip()}')
        return False
    print(f'[git] OK   commit "{msg}"')

    # Step 4-6: git pull --rebase --autostash (stash/rebase/popを1コマンドに統合)
    #   未ステージの変更があれば自動でstash→rebase→popまで行うため、
    #   別プロセスに分けた場合に生じるレースウィンドウがほぼ無くなる。
    #   それでも稀に失敗した場合はrebaseを中断してリトライする。
    for attempt in range(1, MAX_PULL_RETRIES + 1):
        r = run(['git', '-C', repo, 'pull', '--rebase', '--autostash', 'origin', 'main'])
        if r.returncode == 0:
            print('[git] OK   pull --rebase --autostash origin main'
                  + (f' (attempt {attempt})' if attempt > 1 else ''))
            break
        print(f'[git] WARN pull --rebase --autostash 失敗 (attempt {attempt}/{MAX_PULL_RETRIES}): '
              f'{r.stderr.strip()}')
        # rebase進行中なら中断（進行中でなければ何もせずエラーになるだけで害はない）
        abort = run(['git', '-C', repo, 'rebase', '--abort'])
        if abort.returncode == 0:
            print('[git] WARN  rebase --abort 実行済み')
        if attempt == MAX_PULL_RETRIES:
            print('[git] ERROR pull --rebase --autostash: リトライ上限到達')
            return False
        time.sleep(2)

    # Step 7: git push
    r = run(['git', '-C', repo, 'push', 'origin', 'main'])
    if r.returncode != 0:
        print(f'[git] ERROR push: {r.stderr.strip()}')
        return False
    print('[git] OK   push origin main')

    return True


# ── main ──────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser(description='MT5履歴をhistory.csvに同期')
    ap.add_argument('--broker', help='単一ブローカー指定（省略時は全有効ブローカー）')
    ap.add_argument('--days',   type=int, default=14,
                    help='取得日数 (default: 14)')
    ap.add_argument('--no-push', action='store_true',
                    help='git pushをスキップ（ローカル確認用）')
    args = ap.parse_args()

    now_jst = datetime.now(JST).strftime('%Y-%m-%d %H:%M:%S')
    print(f'=== sync_history.py  {now_jst} JST  days={args.days} ===')

    if args.broker and args.broker not in BROKERS:
        print(f'[ERROR] 不明なブローカー: {args.broker}')
        sys.exit(1)

    # データ収集
    df_new = collect_all(args.days, only_broker=args.broker)

    added = 0
    if df_new.empty:
        # 取引0件でも account_snapshot.csv の同期は続行(git_push は差分無しならskip)
        print('[INFO] 新規データなし。')
    else:
        # マージ & 保存
        df_merged, added = merge_with_csv(df_new)
        df_merged.to_csv(HISTORY_CSV, index=False)
        print(f'\n[OK] history.csv: {len(df_merged)}件 (新規 +{added}件)')

    # git push
    if args.no_push:
        print('[INFO] --no-push: git pushスキップ')
    else:
        if not git_push(added):
            print('[ERROR] git push失敗 → exit 1')
            sys.exit(1)

    print('=== 完了 ===')


if __name__ == '__main__':
    main()
