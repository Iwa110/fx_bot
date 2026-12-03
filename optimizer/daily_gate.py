"""
daily_gate.py - 日次評価ルーティンの軽量ゲート

daily_step1.py / grid_gate_review.py / mr_forward_review.py を順に実行し、
「人間(Claude)が分析すべき異常があるか」だけを判定して JSON を標準出力する。
flags が空なら summary をそのまま通知して終了してよい(prompts/daily_analysis.md)。

flags 条件:
  - script_error        : 3スクリプトのいずれかが非0終了 / JSON解析失敗
  - fs_slippage         : LIVE Grid の float-stop(_FS) 実損 > 設定(FLOAT_STOP×LIVE_LOT)×1.3
  - unexpected_trade    : LIVE で想定外の magic/symbol(既知の手動取引は除外)
  - margin              : LIVE でストップアウト([so ...])発生 / account_snapshot.csv の維持率<閾値
  - mr_kill             : MR_AC / MR_CC キルスイッチ(12moPF<1.0 or maxDD>MC95)。BASKET(両ペア合算,
                          strategy_spec.md§16)のバックストップも同じ flag type で検出する。
  - grid_promote        : LIVE Grid ペアが昇格条件(3ヶ月∧TP≥30∧FS発火∧PF>1.2)を達成
  - heartbeat_stale     : vps/heartbeat_check.py の THRESHOLDS を超えて停止中のdaemonを
                          vps/heartbeat.json(sync_history.py経由で1日1回同期)から検出。
                          Discord通知(VPS側, summary_notify.py)と独立した第2の通知経路。
                          同期は1日1回のため最大で前回sync以降+本チェック実行までのラグがある。
  - grid_live_new_entry : LIVE_ENTRY_STOPPED 有効化(2026-12-03 23:15 JST)以降に Grid magic で
                          open_time が存在するトレードを検出。想定外の新規エントリー。
  - mr_ac_hard_stop     : MR_AC OANDA live の実現PnL累積DDがステージ別ハード停止閾値に到達
                          (A:10% / B:20% / C:28% of peak_equity_stage)。
  - mr_ac_dd_warn       : 同閾値の 80% に到達(接近警告)。
  - mr_ac_pf_low        : n>=30 トレード以降 live PF < 1.0。
  - mr_ac_demo_ratio    : n>=30 トレード以降 live 平均 < demo 平均x50%。
  - mr_ac_8w_pnl        : 直近8週損益合計 < 0。
  - mr_ac_state_missing : state file(mr_monitor_state_AUDCAD_oanda_live.json)未同期。
                          sync_history.py 後 git pull で解消。DD系フラグはスキップ。
  - mr_ac_promote_ready : 昇格条件達成(A→B: 4週/n20/PF1.2/demo70%/DD6% /
                          B→C: 12週/net42k/DD12%/残高52万)。lot変更+daemon再起動で移行可。

Usage:
    python optimizer/daily_gate.py               # JSON (flags + summary)
    python optimizer/daily_gate.py --days 3      # LIVE逸脱の検査窓(日, JST)
    python optimizer/daily_gate.py --verbose     # 各スクリプトの生出力も同梱
"""

import argparse
import ast
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

JST = timezone(timedelta(hours=9))
OPT_DIR = Path(__file__).resolve().parent
REPO = OPT_DIR.parent
HISTORY_CSV = OPT_DIR / 'history.csv'
SNAPSHOT_CSV = OPT_DIR / 'account_snapshot.csv'   # vps/account_snapshot.py が1時間毎に追記
GRID_MONITOR = REPO / 'vps' / 'grid_monitor.py'
VPS_DIR = REPO / 'vps'
HEARTBEAT_JSON = VPS_DIR / 'heartbeat.json'   # sync_history.py が1日1回同期

LIVE_BROKER = 'oanda_live'
FS_SLIP_MULT = 1.3
MARGIN_LEVEL_MIN = 150.0        # grid_monitor LIVE_MARGIN_LEVEL_MIN と同値
PROMO = {'days': 90, 'tp': 30, 'fs': 1, 'pf': 1.2}   # grid_forward_test_plan.md
MR_PAIRS = {'AUDCAD': 'MR', 'CADCHF': 'MR_CC'}      # mr_forward_review --pair / summary表示名

# 確定Grid 4本(LIVE で想定する magic/symbol)
LIVE_GRID = {20260034: 'AUDCAD', 20260038: 'CADCHF', 20260036: 'AUDNZD', 20260035: 'EURGBP'}

# MR_AC OANDA live 監視
MR_AC_MAGIC  = 20260050
MR_AC_SYMBOL = 'AUDCAD'
MR_MONITOR   = REPO / 'vps' / 'mr_monitor.py'
MR_AC_STATE_FILE = VPS_DIR / ('mr_monitor_state_' + MR_AC_SYMBOL + '_' + LIVE_BROKER + '.json')
# LIVE_ENTRY_STOPPED を有効化した時刻(UTC)。これ以降の Grid LIVE open_time は逸脱。
_LIVE_ENTRY_STOP_UTC = datetime(2026, 12, 3, 14, 15, 0, tzinfo=timezone.utc)
_MR_AC_DD_WARN_RATIO = 0.8  # ハード停止閾値の何割で接近警告を出すか

# 自動売買と無関係と確認済みの手動取引(CLAUDE.md「既知の手動取引」) (open or close time, magic, symbol)
KNOWN_MANUAL = {
    ('2026-09-07 11:07:45', 0, 'USDJPY'),
    ('2026-10-08 02:14:14', 0, 'USDJPY'),
}


def is_known_manual(r) -> bool:
    for col in ('open_time', 'close_time'):
        t = r[col]
        if pd.notna(t) and (t.strftime('%Y-%m-%d %H:%M:%S'), int(r['magic']), r['symbol']) in KNOWN_MANUAL:
            return True
    return False


def load_mr_stage_cfg() -> dict:
    """mr_monitor.py から STAGE_CFG を AST で読む。失敗時は空dict。"""
    try:
        tree = ast.parse(MR_MONITOR.read_text(encoding='utf-8'))
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                if getattr(node.targets[0], 'id', None) == 'STAGE_CFG':
                    return ast.literal_eval(node.value)
    except Exception:
        pass
    return {}


def load_mr_state_stage() -> tuple[str, dict, bool]:
    """mr_monitor_state_AUDCAD_oanda_live.json から current_stage と state を読む。
    戻り値: (stage, state_dict, found). found=False なら state_dict は空dict。"""
    try:
        with open(MR_AC_STATE_FILE, encoding='utf-8') as f:
            state = json.load(f)
        return state.get('current_stage', 'A'), state, True
    except FileNotFoundError:
        return 'A', {}, False
    except Exception:
        return 'A', {}, False


def load_grid_constants() -> tuple[dict, dict]:
    """grid_monitor.py(MT5依存でimport不可)から FLOAT_STOP/LIVE_LOT 辞書を静的に読む。"""
    tree = ast.parse(GRID_MONITOR.read_text(encoding='utf-8'))
    found = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            name = getattr(node.targets[0], 'id', None)
            if name in ('FLOAT_STOP_PER_PAIR', 'LIVE_LOT_PER_PAIR'):
                found[name] = ast.literal_eval(node.value)
    return found['FLOAT_STOP_PER_PAIR'], found['LIVE_LOT_PER_PAIR']


def run_script(args: list) -> tuple[int, str, str]:
    try:
        r = subprocess.run([sys.executable] + args, cwd=REPO, capture_output=True,
                           text=True, timeout=600)
        return r.returncode, r.stdout, r.stderr
    except Exception as e:  # timeout 等
        return -1, '', repr(e)


def pf_of(s: pd.Series) -> float:
    w = s[s > 0].sum()
    l = -s[s < 0].sum()
    return w / l if l > 0 else (float('inf') if w > 0 else float('nan'))


def load_history() -> pd.DataFrame:
    df = pd.read_csv(HISTORY_CSV)
    if 'broker' not in df.columns:
        df['broker'] = 'legacy_demo'
    df['broker'] = df['broker'].fillna('legacy_demo')
    df['open_time'] = pd.to_datetime(df['open_time'], format='mixed')
    df['close_time'] = pd.to_datetime(df['close_time'], format='mixed')
    df['date_jst'] = df['close_time'].dt.tz_localize('UTC').dt.tz_convert(JST).dt.date
    df['comment'] = df['comment'].fillna('').astype(str)
    df['live'] = df['broker'] == LIVE_BROKER
    return df


def check_live(df: pd.DataFrame, since, flags: list):
    live = df[df['live']]
    recent = live[live['date_jst'] >= since]

    # 想定外 magic/symbol
    for _, r in recent.iterrows():
        key = (r['close_time'].strftime('%Y-%m-%d %H:%M:%S'), int(r['magic']), r['symbol'])
        if is_known_manual(r):
            continue
        if LIVE_GRID.get(int(r['magic'])) != r['symbol']:
            flags.append({'type': 'unexpected_trade',
                          'detail': f"{key[0]} magic={key[1]} {key[2]} {r['type']} "
                                    f"{r['lots']}lot {r['profit']:+,.0f}円 [{r['comment']}]"})

    # ストップアウト(維持率割れ)
    for _, r in recent[recent['comment'].str.contains(r'\[so ', regex=True)].iterrows():
        key = (r['close_time'].strftime('%Y-%m-%d %H:%M:%S'), int(r['magic']), r['symbol'])
        if is_known_manual(r):
            continue
        flags.append({'type': 'margin',
                      'detail': f"stop-out {key[0]} {key[2]} {r['profit']:+,.0f}円 [{r['comment']}]"})

    # FS スリッページ: 同一(symbol, side, close分)の _FS 決済を1バスケットとして合算
    fs_stop, live_lot = load_grid_constants()
    fs = recent[recent['comment'].str.endswith('_FS')].copy()
    if not fs.empty:
        fs['ckey'] = fs['close_time'].dt.floor('min')
        for (sym, side, t), g in fs.groupby(['symbol', 'type', 'ckey']):
            setting = abs(fs_stop.get(sym, 0.0) * live_lot.get(sym, 0.0))
            loss = -g['profit'].sum()
            if setting > 0 and loss > setting * FS_SLIP_MULT:
                flags.append({'type': 'fs_slippage',
                              'detail': f"{sym} {side} {t} FS実損{loss:,.0f}円 > "
                                        f"設定{setting:,.0f}×{FS_SLIP_MULT}"})


def check_margin_snapshot(since, flags: list) -> str:
    """account_snapshot.csv から LIVE 維持率を検査(検査窓内の最小値)。無ければ 'na'。
    margin_level 空欄 = ノーポジ(margin=0)なので対象外。"""
    if not SNAPSHOT_CSV.exists():
        return 'na'
    try:
        s = pd.read_csv(SNAPSHOT_CSV)
        s = s[s['broker'] == LIVE_BROKER].dropna(subset=['margin_level'])
        s = s[pd.to_datetime(s['date_jst']).dt.date >= since]
        if s.empty:
            return 'na'
        r = s.loc[s['margin_level'].astype(float).idxmin()]
        lv = float(r['margin_level'])
        if lv < MARGIN_LEVEL_MIN:
            flags.append({'type': 'margin',
                          'detail': f"維持率{lv:.0f}% < {MARGIN_LEVEL_MIN:.0f}% ({r['date_jst']})"})
        return f'min{lv:.0f}%'
    except Exception as e:
        flags.append({'type': 'script_error', 'detail': f'account_snapshot.csv: {e!r}'})
        return 'err'


def check_heartbeat_staleness(flags: list) -> str:
    """vps/heartbeat.json(sync_history.py経由で1日1回同期)から、
    vps/heartbeat_check.py の THRESHOLDS を超えて停止中のdaemonを検出する。
    VPS側のDiscord通知(summary_notify.py)と独立した第2の通知経路。
    同期ファイルが無い/古いだけでは異常ではない(sync自体が1日1回のため)。"""
    if not HEARTBEAT_JSON.exists():
        return 'na'
    try:
        sys.path.insert(0, str(VPS_DIR))
        import heartbeat_check as hb  # MT5非依存・純stdlib、Mac/cloud側でもimport可能

        with open(HEARTBEAT_JSON, encoding='utf-8') as f:
            hb_data = json.load(f)

        now = datetime.now()
        stale = []
        for script, threshold_min in hb.THRESHOLDS.items():
            last_str = hb_data.get(script)
            if not last_str:
                continue   # 未記録(導入前/初回起動前)はここでは二重に騒がない
            last = datetime.strptime(last_str, '%Y-%m-%d %H:%M:%S')
            elapsed = (now - last).total_seconds() / 60
            if elapsed > threshold_min:
                stale.append(script)
                flags.append({'type': 'heartbeat_stale',
                              'detail': f'{script}: {elapsed:.0f}分停止中(閾値{threshold_min}分, sync時点)'})
        return f'stale{len(stale)}' if stale else 'ok'
    except Exception as e:
        flags.append({'type': 'script_error', 'detail': f'heartbeat.json: {e!r}'})
        return 'err'


def check_grid_live_new_entries(df: pd.DataFrame, flags: list):
    """LIVE_ENTRY_STOPPED 有効化以降に Grid magic で open_time が存在するトレードを検査。
    history.csv は決済済みトレードのみ含むため、発覚はクローズ後になるラグがある。"""
    live = df[df['live'] & df['magic'].isin(LIVE_GRID.keys())]
    if live.empty:
        return
    ot = live['open_time']
    if ot.dt.tz is None:
        ot = ot.dt.tz_localize('UTC')
    new = live[ot >= _LIVE_ENTRY_STOP_UTC]
    if new.empty:
        return
    by_sym = new.groupby('symbol').size().to_dict()
    flags.append({'type': 'grid_live_new_entry',
                  'detail': (f'LIVE_ENTRY_STOPPED 後に Grid 新規建玉 {len(new)}件: {by_sym} '
                             f'(最古 open={ot[new.index].min()})')})


def check_mr_ac_stage(flags: list) -> str:
    """MR_AC OANDA live の段階別DD / PF / demo比 / 週次PnL を検査して flags に追記。
    実現PnL累積を equity の代理指標とするため、未実現損益分のラグがある。"""
    stage_cfg  = load_mr_stage_cfg()
    stage, state, state_found = load_mr_state_stage()

    if not state_found:
        flags.append({'type': 'mr_ac_state_missing',
                      'detail': (f'state file 未同期: {MR_AC_STATE_FILE.name}。'
                                 'sync_history.py 実行後 git pull で解消。'
                                 'DD系フラグ(hard_stop/dd_warn)はスキップ。')})

    # mr_ac_weekly_report は同じ optimizer/ にあるので直接 import
    sys.path.insert(0, str(OPT_DIR))
    try:
        import mr_ac_weekly_report as _mr_rep
        r = _mr_rep.build_report(n_weeks=8)
    except Exception as e:
        flags.append({'type': 'script_error', 'detail': f'mr_ac_weekly_report: {e!r}'})
        return f'MR_AC stage={stage} report_err'

    if 'error' in r:
        return f'MR_AC stage={stage} {r["error"]}'

    n = r['n_live_clusters']
    if n == 0:
        return f'MR_AC stage={stage} n=0 待機中'

    # (b) ハード停止DD 接近/到達(state_found=True かつ peak_equity_stage > 0 の時のみ)
    cfg = stage_cfg.get(stage, {})
    hard_dd_pct = cfg.get('hard_stop_dd_pct', 0.10)
    peak_dd     = r['peak_dd_jpy']
    peak_equity = float(state.get('peak_equity_stage', 0)) if state_found else 0.0
    if state_found and peak_equity > 0:
        dd_ratio = peak_dd / peak_equity
        if dd_ratio >= hard_dd_pct:
            flags.append({'type': 'mr_ac_hard_stop',
                          'detail': (f'stage={stage} DD到達 {dd_ratio:.1%} >= {hard_dd_pct:.0%} '
                                     f'peak_dd={peak_dd:,.0f}円 peak_eq={peak_equity:,.0f}円')})
        elif dd_ratio >= hard_dd_pct * _MR_AC_DD_WARN_RATIO:
            flags.append({'type': 'mr_ac_dd_warn',
                          'detail': (f'stage={stage} DD接近 {dd_ratio:.1%} '
                                     f'>= {hard_dd_pct:.0%}x{_MR_AC_DD_WARN_RATIO:.0%} '
                                     f'peak_dd={peak_dd:,.0f}円 peak_eq={peak_equity:,.0f}円')})

    # (c) 30トレード以降 live PF<1.0
    if n >= 30 and r['live_pf'] < 1.0:
        flags.append({'type': 'mr_ac_pf_low',
                      'detail': f'stage={stage} n={n} live PF={r["live_pf"]:.2f} < 1.0'})

    # (d) 1トレード平均 < demo×50%
    demo_ratio = r.get('demo_ratio')
    if n >= 30 and demo_ratio is not None and demo_ratio < 0.5:
        flags.append({'type': 'mr_ac_demo_ratio',
                      'detail': (f'stage={stage} n={n} live/demo={demo_ratio:.2f} < 50% '
                                 f'live_avg={r["live_avg_per_trade"]:,.0f} '
                                 f'demo_scaled={r["demo_avg_scaled"]:,.0f}円')})

    # (e) 直近8週損益<0
    last8w = r['last_8w_pnl_jpy']
    if len(r.get('weekly_detail', [])) >= 8 and last8w < 0:
        flags.append({'type': 'mr_ac_8w_pnl',
                      'detail': f'stage={stage} 直近8週PnL={last8w:,.0f}円 < 0'})

    # 昇格準備チェック
    _check_mr_ac_promote_ready(r, stage, state_found, state, peak_equity, flags)

    return (f'MR_AC stage={stage} n={n} PF={r["live_pf"]:.2f} '
            f'DD{peak_dd / 1e4:.1f}万 8w={last8w:+,.0f}円')


def _check_mr_ac_promote_ready(r: dict, stage: str, state_found: bool,
                                state: dict, peak_equity: float, flags: list):
    """MR_AC OANDA live の昇格条件チェック。達成時に mr_ac_promote_ready を追加。
    条件(strategy_spec / lot_plan_2026-12.md rev.3 昇格基準):
      A→B: 4週以上 ∧ n>=20 ∧ live PF>=1.2 ∧ demo比>=70% ∧ 実現DD<=6%
      B→C: 12週以上 ∧ 累計net>=42,000円 ∧ 実現DD<=12% ∧ 残高>=520,000円
    DD は peak_dd_jpy / peak_equity (state_found=True の時のみ評価)。
    """
    n       = r['n_live_clusters']
    n_weeks = len(r.get('weekly_detail', []))
    pf      = r['live_pf']
    net     = r['live_net_jpy']
    peak_dd = r['peak_dd_jpy']
    demo_ratio = r.get('demo_ratio')

    if stage == 'A':
        # A→B 条件
        dd_ok = True
        if state_found and peak_equity > 0:
            dd_ok = (peak_dd / peak_equity) <= 0.06
        elif not state_found:
            dd_ok = False   # DD評価不可は条件未達扱い
        conds = {
            'weeks>=4': n_weeks >= 4,
            'n>=20':    n >= 20,
            'PF>=1.2':  pf >= 1.2,
            'demo>=70%': demo_ratio is not None and demo_ratio >= 0.7,
            'DD<=6%':   dd_ok,
        }
        if all(conds.values()):
            flags.append({'type': 'mr_ac_promote_ready',
                          'detail': (f'A→B 昇格条件達成: {n_weeks}週/{n}T/PF{pf:.2f}/'
                                     f'demo{(demo_ratio or 0):.0%}/DD条件OK。'
                                     f'lot 0.1→0.2 & daemon再起動で移行可。')})
        else:
            unmet = [k for k, v in conds.items() if not v]
            # 達成から1条件だけ欠けている時だけ接近通知(情報としてcontextへ入るのみ=フラグ不追加)

    elif stage == 'B':
        # B→C 条件: 残高は account_snapshot.csv から取得
        balance = _get_live_balance()
        dd_ok = True
        if state_found and peak_equity > 0:
            dd_ok = (peak_dd / peak_equity) <= 0.12
        elif not state_found:
            dd_ok = False
        conds = {
            'weeks>=12': n_weeks >= 12,
            'net>=42k':  net >= 42000,
            'DD<=12%':   dd_ok,
            'bal>=520k': balance is None or balance >= 520000,
        }
        if all(conds.values()):
            bal_str = f'{balance:,.0f}円' if balance is not None else 'na'
            flags.append({'type': 'mr_ac_promote_ready',
                          'detail': (f'B→C 昇格条件達成: {n_weeks}週/net{net:,.0f}円/'
                                     f'DD条件OK/残高{bal_str}。'
                                     f'lot 0.2→0.3 & daemon再起動で移行可。')})


def _get_live_balance() -> float | None:
    """account_snapshot.csv から LIVE 口座の最新残高を取得。なければ None。"""
    if not SNAPSHOT_CSV.exists():
        return None
    try:
        s = pd.read_csv(SNAPSHOT_CSV)
        s = s[s['broker'] == LIVE_BROKER]
        if s.empty or 'balance' not in s.columns:
            return None
        s = s.dropna(subset=['balance'])
        if s.empty:
            return None
        return float(s.iloc[-1]['balance'])
    except Exception:
        return None


def check_grid_promotion(df: pd.DataFrame, today, flags: list) -> list:
    """LIVE 確定Grid ペア別の昇格進捗。達成ペアは flag。進捗文字列を返す。"""
    prog = []
    live = df[df['live']]
    for magic, sym in LIVE_GRID.items():
        g = live[(live['magic'] == magic) & (live['symbol'] == sym)]
        if g.empty:
            continue
        days = (today - g['date_jst'].min()).days
        n_tp = int((g['profit'] > 0).sum())
        fsr = g[g['comment'].str.endswith('_FS')]
        n_fs = int(fsr['close_time'].dt.floor('min').nunique())   # バスケット単位
        pf = pf_of(g['profit'])
        ok = (days >= PROMO['days'] and n_tp >= PROMO['tp'] and n_fs >= PROMO['fs']
              and pf > PROMO['pf'])
        prog.append(f"{sym} {days}d/TP{n_tp}/FS{n_fs}/PF{pf:.2f}")
        if ok:
            flags.append({'type': 'grid_promote',
                          'detail': f"{sym} LIVE昇格条件達成 {days}d TP{n_tp} FS{n_fs} PF{pf:.2f}"})
    return prog


def main():
    ap = argparse.ArgumentParser(description='日次評価ゲート(JSON出力)')
    ap.add_argument('--days', type=int, default=2,
                    help='LIVE逸脱(想定外取引/FS/stop-out)の検査窓 日数(JST, 当日含む)')
    ap.add_argument('--verbose', action='store_true', help='各スクリプトの生出力を同梱')
    args = ap.parse_args()

    flags, raw = [], {}
    today = datetime.now(JST).date()
    since = today - timedelta(days=args.days - 1)

    # ── 1) 3スクリプトを順に実行 ──
    rc, out, err = run_script(['optimizer/daily_step1.py'])
    raw['daily_step1'] = out
    if rc != 0:
        flags.append({'type': 'script_error', 'detail': f'daily_step1 rc={rc}: {err.strip()[-300:]}'})

    grid = None
    rc, out, err = run_script(['optimizer/grid_gate_review.py', '--json'])
    raw['grid_gate_review'] = out
    try:
        if rc != 0:
            raise RuntimeError(f'rc={rc}: {err.strip()[-300:]}')
        grid = json.loads(out)
    except Exception as e:
        flags.append({'type': 'script_error', 'detail': f'grid_gate_review {e}'})

    mrs = {}
    for pair in MR_PAIRS:
        rc, out, err = run_script(['optimizer/mr_forward_review.py', '--json', '--pair', pair])
        raw[f'mr_forward_review_{pair}'] = out
        try:
            if rc != 0:
                raise RuntimeError(f'rc={rc}: {err.strip()[-300:]}')
            mrs[pair] = json.loads(out)
        except Exception as e:
            mrs[pair] = None
            flags.append({'type': 'script_error', 'detail': f'mr_forward_review {pair} {e}'})

    # バスケット・キルスイッチ(strategy_spec.md§16): 個別キルスイッチ(上記)が未発火でも
    # AUDCAD+CADCHF合算の複合ドローダウン/相関構造の変化を捕捉するバックストップ層。
    mr_basket = None
    rc, out, err = run_script(['optimizer/mr_forward_review.py', '--json', '--basket'])
    raw['mr_forward_review_BASKET'] = out
    try:
        if rc != 0:
            raise RuntimeError(f'rc={rc}: {err.strip()[-300:]}')
        mr_basket = json.loads(out)
    except Exception as e:
        flags.append({'type': 'script_error', 'detail': f'mr_forward_review BASKET {e}'})

    # ── 2) history.csv から LIVE 逸脱 / 昇格 / 当日損益 ──
    live_today = demo_today = 0.0
    n_live_today = 0
    grid_prog = []
    try:
        df = load_history()
        check_live(df, since, flags)
        check_grid_live_new_entries(df, flags)
        grid_prog = check_grid_promotion(df, today, flags)
        t = df[df['date_jst'] == today]
        live_today = float(t[t['live']]['profit'].sum())
        n_live_today = int(t['live'].sum())
        demo_today = float(t[~t['live']]['profit'].sum())
    except Exception as e:
        flags.append({'type': 'script_error', 'detail': f'history.csv解析: {e!r}'})
    margin = check_margin_snapshot(since, flags)
    heartbeat = check_heartbeat_staleness(flags)
    mr_ac_txt = check_mr_ac_stage(flags)

    # ── 3) MR_AC / MR_CC キルスイッチ ──
    mr_txts = []
    for pair, label in MR_PAIRS.items():
        mr = mrs.get(pair)
        if mr is None:
            mr_txts.append(f'{label}:NA')
            continue
        if mr.get('n', 0) == 0:
            mr_txts.append(f'{label}:待機')
            continue
        mr_txts.append(f"{label}:n{mr['n']} PF{float(mr['pf']):.2f} DD{float(mr['max_dd'])/1e4:.1f}万")
        kill = mr.get('kill', {})
        if kill.get('TRIGGER'):
            why = [k for k in ('pf12_lt_1', 'dd_gt_mc95') if kill.get(k)]
            flags.append({'type': 'mr_kill',
                          'detail': f"{label} キルスイッチ {','.join(why)} "
                                    f"12moPF={float(mr['pf_12mo']):.2f} "
                                    f"maxDD={float(mr['max_dd']):,.0f}/MC95={float(mr['mc95_jpy']):,.0f}円"})

    if mr_basket is not None and mr_basket.get('n', 0) > 0:
        mr_txts.append(f"BASKET:n{mr_basket['n']} PF{float(mr_basket['pf']):.2f} "
                       f"DD{float(mr_basket['max_dd'])/1e4:.1f}万")
        bkill = mr_basket.get('kill', {})
        if bkill.get('TRIGGER'):
            why = [k for k in ('pf12_lt_1', 'dd_gt_mc95') if bkill.get(k)]
            flags.append({'type': 'mr_kill',
                          'detail': f"BASKET(AUDCAD+CADCHF) キルスイッチ {','.join(why)} "
                                    f"12moPF={float(mr_basket['pf_12mo']):.2f} "
                                    f"maxDD={float(mr_basket['max_dd']):,.0f}/"
                                    f"basket_req_cap_99={float(mr_basket['mc95_jpy']):,.0f}円"})

    grid_txt = grid['summary'].replace('Grid ', '') if grid else 'NA'
    tail = f"要確認{len(flags)}件:" + ','.join(sorted({f['type'] for f in flags})) \
        if flags else '異常なし・監視継続'
    summary = (f"FX {today:%m-%d} 実{live_today:+,.0f}円({n_live_today}) / "
               f"demo{demo_today:+,.0f}円 / Grid:{grid_txt} / {' '.join(mr_txts)} / {tail}")

    result = {
        'date': str(today),
        'flags': flags,
        'summary': summary,
        'context': {'live_window_since': str(since), 'margin_level': margin,
                    'grid_live_progress': grid_prog, 'heartbeat': heartbeat,
                    'mr_ac_live': mr_ac_txt},
    }
    if args.verbose:
        result['raw'] = raw
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
