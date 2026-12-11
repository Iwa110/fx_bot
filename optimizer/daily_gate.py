"""
daily_gate.py - 日次評価ルーティンの軽量ゲート

「人間(Claude)が分析すべき異常があるか」だけを判定して JSON を標準出力する。
flags が空なら summary をそのまま通知して終了してよい(prompts/daily_analysis.md)。

対象は「いま稼働中の戦略」(STRATEGIES, 2026-12-11 時点):
  実弾(oanda_live): MR_AC AUDCAD 20260050 / SHK_UJ USDJPY 20260060 /
                    Grid 4本(新規エントリー停止中・建玉の決済のみ許容)
  demo(axiory/exness): MR_CC CADCHF 20260051 / MR_GN GBPNZD 20260052 /
                       MR_NC NZDCAD 20260053 / GTB_UJ USDJPY 20260070
戦略を足す/止めたら STRATEGIES と LIVE_ALLOWED を直すこと。

データ: VPS の sync_history.py が毎日 19:50 JST に push する
  optimizer/history.csv(決済済み取引) / vps/heartbeat.json / optimizer/account_snapshot.csv /
  vps/mr_monitor_state_AUDCAD_oanda_live.json / vps/shock_monitor_state_USDJPY_oanda_live.json
平日 07:30 JST の実行時点で見えるのは「前回 sync(前夜 19:50)まで」。集計窓は
前回 sync 時刻から遡って 24h(月曜は 72h、金曜夜〜日曜分をまとめて見る)。

flags 条件:
  - script_error        : mr_forward_review / daily_step1 の非0終了・JSON解析失敗、CSV解析失敗
  - unexpected_trade    : LIVE で LIVE_ALLOWED 以外の magic/symbol(既知の手動取引は除外)
  - live_lot_mismatch   : SHK_UJ LIVE の lot が shock_monitor.py LIVE_LOT_PER_PAIR と不一致
  - margin              : LIVE でストップアウト([so ...]) / account_snapshot.csv の維持率<閾値
  - fs_slippage         : LIVE Grid の float-stop(_FS) 実損 > 設定×1.3(停止中Gridの残建玉向け)
  - grid_live_new_entry : LIVE_ENTRY_STOPPED(2026-12-03 23:15 JST)以降に Grid magic の建玉
  - mr_kill             : MR_AC / MR_CC キルスイッチ(12moPF<1.0 or maxDD>MC95)+ BASKET
  - mr_ac_hard_stop / mr_ac_dd_warn / mr_ac_pf_low / mr_ac_demo_ratio / mr_ac_8w_pnl /
    mr_ac_state_missing / mr_ac_promote_ready : MR_AC OANDA live の段階管理(従来通り)
  - shk_hard_stop       : SHK_UJ LIVE の実現DD(live開始以降の累積PnLのピークからの下落)が
                          LIVE_MAX_DD_JPY(80,000円)に到達、または state の hard_stop_active=true
  - shk_dd_warn         : 同 80% に到達(接近警告)
  - heartbeat_stale     : 稼働中戦略の daemon が sync 時点で閾値を超えて heartbeat 未更新
                          (比較基準は sync 時刻。旧版は cloud の現在時刻と比べており毎日全件誤検知)
  - heartbeat_missing   : 稼働中戦略の heartbeat キー自体が heartbeat.json に無い
  - sync_stale          : 最新 heartbeat が 26h より古い(VPS の sync_history.py が止まっている)

Usage:
    python3.13 optimizer/daily_gate.py               # JSON (flags + summary)
    python3.13 optimizer/daily_gate.py --days 3      # 集計窓を 3日に固定(既定: 自動 1日/月曜3日)
    python3.13 optimizer/daily_gate.py --verbose     # 各スクリプトの生出力も同梱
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
HEARTBEAT_JSON = VPS_DIR / 'heartbeat.json'   # sync_history.py が1日1回同期(時刻は VPS の JST)

LIVE_BROKER = 'oanda_live'
DEMO_BROKER = 'axiory'          # 主デモ(円口座)。exness はセント/USD 口座のため円合算しない
FS_SLIP_MULT = 1.3
MARGIN_LEVEL_MIN = 150.0        # grid_monitor LIVE_MARGIN_LEVEL_MIN と同値
MR_PAIRS = {'AUDCAD': 'MR_AC', 'CADCHF': 'MR_CC'}  # mr_forward_review --pair (キル判定のみ)
SYNC_STALE_HOURS = 26           # sync は毎日 19:50 JST。これより古ければ VPS 側の同期停止
CLUSTER_MIN = '10min'           # 同一口座で 10分以内に決済されたレッグ群 = 1トレード

# 確定Grid 4本(LIVE。2026-12-03 から新規エントリー停止、残建玉の決済のみ)
LIVE_GRID = {20260034: 'AUDCAD', 20260038: 'CADCHF', 20260036: 'AUDNZD', 20260035: 'EURGBP'}

# いま稼働中の戦略。hb = heartbeat.json のキー、hb_min = 許容停止(分, sync時点)
STRATEGIES = {
    'MR_AC':  {'magic': 20260050, 'symbol': 'AUDCAD', 'live': True, 'hb_min': 15,
               'hb': ['mr_monitor_AUDCAD_oanda_live', 'mr_monitor_AUDCAD_axiory',
                      'mr_monitor_AUDCAD_exness']},
    'SHK_UJ': {'magic': 20260060, 'symbol': 'USDJPY', 'live': True, 'hb_min': 10,
               'hb': ['shock_monitor_USDJPY_oanda_live', 'shock_monitor_USDJPY_axiory',
                      'shock_monitor_USDJPY_exness']},
    'MR_CC':  {'magic': 20260051, 'symbol': 'CADCHF', 'live': False, 'hb_min': 15,
               'hb': ['mr_monitor_CADCHF_axiory', 'mr_monitor_CADCHF_exness']},
    'MR_GN':  {'magic': 20260052, 'symbol': 'GBPNZD', 'live': False, 'hb_min': 15,
               'hb': ['mr_monitor_GBPNZD_axiory', 'mr_monitor_GBPNZD_exness']},
    'MR_NC':  {'magic': 20260053, 'symbol': 'NZDCAD', 'live': False, 'hb_min': 15,
               'hb': ['mr_monitor_NZDCAD_axiory', 'mr_monitor_NZDCAD_exness']},
    'GTB_UJ': {'magic': 20260070, 'symbol': 'USDJPY', 'live': False, 'hb_min': 10,
               'hb': ['gotobi_monitor_USDJPY_axiory', 'gotobi_monitor_USDJPY_exness']},
    # Grid LIVE は新規停止中だが daemon は決済用に稼働を続ける(落ちると残建玉を管理できない)
    'GRID_LIVE': {'magics': list(LIVE_GRID), 'live': True, 'demo': False, 'hb_min': 10,
                  'hb': ['grid_monitor_' + s + '_oanda_live' for s in LIVE_GRID.values()]},
}

# LIVE で建玉・決済してよい (magic, symbol)。Grid は open_time が停止前なら決済のみ許容。
LIVE_ALLOWED = {(20260050, 'AUDCAD'), (20260060, 'USDJPY')}

# MR_AC OANDA live 監視
MR_AC_MAGIC  = 20260050
MR_AC_SYMBOL = 'AUDCAD'
MR_MONITOR   = REPO / 'vps' / 'mr_monitor.py'
MR_AC_STATE_FILE = VPS_DIR / ('mr_monitor_state_' + MR_AC_SYMBOL + '_' + LIVE_BROKER + '.json')
# LIVE_ENTRY_STOPPED を有効化した時刻(UTC)。これ以降の Grid LIVE open_time は逸脱。
_LIVE_ENTRY_STOP_UTC = datetime(2026, 12, 3, 14, 15, 0, tzinfo=timezone.utc)
_MR_AC_DD_WARN_RATIO = 0.8  # ハード停止閾値の何割で接近警告を出すか

# SHK_UJ OANDA live 監視(vps/shock_monitor.py の定数を AST で読む)
SHK_MAGIC = 20260060
SHK_SYMBOL = 'USDJPY'
SHOCK_MONITOR = REPO / 'vps' / 'shock_monitor.py'
SHK_STATE_FILE = VPS_DIR / ('shock_monitor_state_' + SHK_SYMBOL + '_' + LIVE_BROKER + '.json')
_SHK_DD_WARN_RATIO = 0.8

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


def load_shock_constants() -> tuple[float, float]:
    """shock_monitor.py から (USDJPY live lot, LIVE_MAX_DD_JPY) を静的に読む。
    読めなければ (0.2, 80000.0)(2026-12-11 ユーザー指定値)。"""
    lot, max_dd = 0.2, 80000.0
    try:
        tree = ast.parse(SHOCK_MONITOR.read_text(encoding='utf-8'))
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                name = getattr(node.targets[0], 'id', None)
                if name == 'LIVE_LOT_PER_PAIR':
                    lot = float(ast.literal_eval(node.value).get(SHK_SYMBOL, lot))
                elif name == 'LIVE_MAX_DD_JPY':
                    max_dd = float(ast.literal_eval(node.value))
    except Exception:
        pass
    return lot, max_dd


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


def load_heartbeat() -> dict:
    if not HEARTBEAT_JSON.exists():
        return {}
    with open(HEARTBEAT_JSON, encoding='utf-8') as f:
        return json.load(f)


def sync_ref_time(hb: dict) -> datetime | None:
    """heartbeat.json の最新時刻 = VPS が sync した時刻(JST, aware)。無ければ None。"""
    ts = []
    for v in hb.values():
        try:
            ts.append(datetime.strptime(v, '%Y-%m-%d %H:%M:%S'))
        except Exception:
            continue
    return max(ts).replace(tzinfo=JST) if ts else None


def window_start(ref: datetime, days: int | None) -> datetime:
    """集計窓の開始(JST aware)。既定は sync 時刻から 24h、sync が日曜なら 72h(金曜夜から)。"""
    if days is None:
        days = 3 if ref.weekday() == 6 else 1
    return ref - timedelta(days=days)


def in_window(df: pd.DataFrame, start_jst: datetime) -> pd.DataFrame:
    """close_time(UTC naive) >= start_jst の行。"""
    start_utc = start_jst.astimezone(timezone.utc).replace(tzinfo=None)
    return df[df['close_time'] >= start_utc]


def check_live(df: pd.DataFrame, start_jst: datetime, flags: list):
    live = df[df['live']]
    recent = in_window(live, start_jst)
    shk_lot, _ = load_shock_constants()

    for _, r in recent.iterrows():
        key = (r['close_time'].strftime('%Y-%m-%d %H:%M:%S'), int(r['magic']), r['symbol'])
        if is_known_manual(r):
            continue
        allowed = (key[1], key[2]) in LIVE_ALLOWED or LIVE_GRID.get(key[1]) == key[2]
        if not allowed:
            flags.append({'type': 'unexpected_trade',
                          'detail': f"{key[0]} magic={key[1]} {key[2]} {r['type']} "
                                    f"{r['lots']}lot {r['profit']:+,.0f}円 [{r['comment']}]"})
        elif key[1] == SHK_MAGIC and abs(float(r['lots']) - shk_lot) > 1e-9:
            flags.append({'type': 'live_lot_mismatch',
                          'detail': f"SHK_UJ {key[0]} {r['lots']}lot (設定{shk_lot}lot) "
                                    f"{r['profit']:+,.0f}円"})

    # ストップアウト(維持率割れ)
    for _, r in recent[recent['comment'].str.contains(r'\[so ', regex=True)].iterrows():
        key = (r['close_time'].strftime('%Y-%m-%d %H:%M:%S'), int(r['magic']), r['symbol'])
        if is_known_manual(r):
            continue
        flags.append({'type': 'margin',
                      'detail': f"stop-out {key[0]} {key[2]} {r['profit']:+,.0f}円 [{r['comment']}]"})

    # FS スリッページ(停止中 Grid の残建玉向け): 同一(symbol, side, close分)を1バスケットとして合算
    fs = recent[recent['comment'].str.endswith('_FS')].copy()
    if not fs.empty:
        fs_stop, live_lot = load_grid_constants()
        fs['ckey'] = fs['close_time'].dt.floor('min')
        for (sym, side, t), g in fs.groupby(['symbol', 'type', 'ckey']):
            setting = abs(fs_stop.get(sym, 0.0) * live_lot.get(sym, 0.0))
            loss = -g['profit'].sum()
            if setting > 0 and loss > setting * FS_SLIP_MULT:
                flags.append({'type': 'fs_slippage',
                              'detail': f"{sym} {side} {t} FS実損{loss:,.0f}円 > "
                                        f"設定{setting:,.0f}×{FS_SLIP_MULT}"})


def check_margin_snapshot(start_jst: datetime, flags: list) -> str:
    """account_snapshot.csv から LIVE 維持率を検査(窓内の最小値)。無ければ 'na'。
    margin_level 空欄 = ノーポジ(margin=0)なので対象外。"""
    if not SNAPSHOT_CSV.exists():
        return 'na'
    try:
        s = pd.read_csv(SNAPSHOT_CSV)
        s = s[s['broker'] == LIVE_BROKER].dropna(subset=['margin_level'])
        s = s[pd.to_datetime(s['date_jst']) >= start_jst.replace(tzinfo=None)]
        if s.empty:
            return 'na(ノーポジ)'
        r = s.loc[s['margin_level'].astype(float).idxmin()]
        lv = float(r['margin_level'])
        if lv < MARGIN_LEVEL_MIN:
            flags.append({'type': 'margin',
                          'detail': f"維持率{lv:.0f}% < {MARGIN_LEVEL_MIN:.0f}% ({r['date_jst']})"})
        return f'min{lv:.0f}%'
    except Exception as e:
        flags.append({'type': 'script_error', 'detail': f'account_snapshot.csv: {e!r}'})
        return 'err'


def check_heartbeats(hb: dict, ref: datetime | None, now_jst: datetime, flags: list) -> dict:
    """稼働中戦略(STRATEGIES)の daemon 死活を sync 時刻基準で検査する。
    heartbeat.json の時刻は VPS ローカル(JST)。sync は1日1回なので「sync した瞬間に
    各 daemon が何分前まで動いていたか」で判定する(cloud の現在時刻と比べない)。
    戻り値: {'status': 'ok'/'stale2'/..., 'alive': n, 'watched': n, 'sync_jst': str, 'sync_age_h': float}"""
    keys = [(name, k, cfg['hb_min'], cfg['live'] and k.endswith('_' + LIVE_BROKER))
            for name, cfg in STRATEGIES.items() for k in cfg['hb']]
    out = {'watched': len(keys), 'alive': 0}
    if ref is None:
        flags.append({'type': 'sync_stale', 'detail': 'heartbeat.json が無い/空(VPS の sync_history.py 未同期)'})
        out['status'] = 'na'
        return out
    age_h = (now_jst - ref).total_seconds() / 3600
    out['sync_jst'] = ref.strftime('%Y-%m-%d %H:%M')
    out['sync_age_h'] = round(age_h, 1)
    if age_h > SYNC_STALE_HOURS:
        flags.append({'type': 'sync_stale',
                      'detail': (f'最終 sync {ref:%m-%d %H:%M} JST から {age_h:.0f}時間。'
                                 'VPS の FX_Sync_History(19:50) が動いていない可能性。'
                                 '取引・死活の判定はその時点のデータ')})
    bad = 0
    for name, key, th, is_live in keys:
        tag = '[実弾] ' if is_live else ''
        last_str = hb.get(key)
        if not last_str:
            bad += 1
            flags.append({'type': 'heartbeat_missing',
                          'detail': f'{tag}{name} {key}: heartbeat.json に記録なし(未起動?)'})
            continue
        try:
            last = datetime.strptime(last_str, '%Y-%m-%d %H:%M:%S').replace(tzinfo=JST)
        except Exception:
            bad += 1
            flags.append({'type': 'script_error', 'detail': f'heartbeat.json {key}: {last_str!r}'})
            continue
        elapsed = (ref - last).total_seconds() / 60
        if elapsed > th:
            bad += 1
            flags.append({'type': 'heartbeat_stale',
                          'detail': (f'{tag}{name} {key}: sync時点で{elapsed:.0f}分停止'
                                     f'(閾値{th}分, 最終{last:%m-%d %H:%M} JST)')})
        else:
            out['alive'] += 1
    out['status'] = f'ng{bad}' if bad else 'ok'
    return out


def cluster_trades(g: pd.DataFrame) -> pd.DataFrame:
    """同一口座・同一magic・近接決済のレッグ群を1トレードに集約(MR の分割エントリー対策)。"""
    if g.empty:
        return g.assign(ckey=pd.Series(dtype='object'))
    g = g.copy()
    g['ckey'] = (g['broker'].astype(str) + '|' + g['magic'].astype(str) + '|' +
                 g['close_time'].dt.floor(CLUSTER_MIN).astype(str))
    return (g.groupby('ckey', as_index=False)
             .agg(close_time=('close_time', 'max'), profit=('profit', 'sum'),
                  broker=('broker', 'first'))
             .sort_values('close_time'))


def realized_dd(profits: pd.Series) -> float:
    """累積実現PnL(0始まり)のピークからの最大下落(円, >=0)。"""
    if profits.empty:
        return 0.0
    cum = profits.cumsum()
    peak = cum.cummax().clip(lower=0.0)
    return float((peak - cum).max())


def _pf_txt(s: pd.Series):
    if s.empty:
        return None
    pf = pf_of(s)
    return 'inf' if pf == float('inf') else round(float(pf), 2)


def strategy_stats(df: pd.DataFrame, start_jst: datetime, ref: datetime) -> dict:
    """稼働中戦略ごとの成績。live=oanda_live、demo=axiory(主デモ, 円)。"""
    start7 = ref - timedelta(days=7)
    out = {}
    for name, cfg in STRATEGIES.items():
        magics = cfg.get('magics') or [cfg['magic']]
        g = df[df['magic'].isin(magics)]
        if 'symbol' in cfg:
            g = g[g['symbol'].str.startswith(cfg['symbol'])]
        st = {}
        for acct, sub in (('live', g[g['live']]), ('demo', g[g['broker'] == DEMO_BROKER])):
            if (acct == 'live' and not cfg['live']) or (acct == 'demo' and not cfg.get('demo', True)):
                continue
            c = cluster_trades(sub)
            w = in_window(c, start_jst)
            w7 = in_window(c, start7)
            st[acct] = {
                'n_win': int(len(w)), 'pnl_win': round(float(w['profit'].sum())),
                'n_7d': int(len(w7)), 'pnl_7d': round(float(w7['profit'].sum())),
                'n_all': int(len(c)), 'pnl_all': round(float(c['profit'].sum())),
                'pf_all': _pf_txt(c['profit']),
                'dd_all': round(realized_dd(c['profit'])),
                'last_close': (str(c['close_time'].max()) if len(c) else None),
            }
        out[name] = st
    return out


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


def check_shk_live(df: pd.DataFrame, flags: list) -> dict:
    """SHK_UJ OANDA live の実現DDを LIVE_MAX_DD_JPY と比較する。
    history.csv の oanda_live magic=20260060 決済を時系列に累積(live 開始以降=全件)。
    state file(sync されていれば)の hard_stop_active も見る。"""
    lot, max_dd = load_shock_constants()
    g = df[df['live'] & (df['magic'] == SHK_MAGIC)].sort_values('close_time')
    cum = float(g['profit'].sum())
    dd = realized_dd(g['profit'])
    cur = 0.0
    if len(g):
        c = g['profit'].cumsum()
        cur = float(max(c.cummax().max(), 0.0) - c.iloc[-1])
    state_hs = None
    if SHK_STATE_FILE.exists():
        try:
            with open(SHK_STATE_FILE, encoding='utf-8') as f:
                state_hs = bool(json.load(f).get('hard_stop_active', False))
        except Exception:
            state_hs = None
    if state_hs:
        flags.append({'type': 'shk_hard_stop',
                      'detail': (f'SHK_UJ state hard_stop_active=true(新規停止中)。'
                                 f'実現累計{cum:+,.0f}円 現DD{cur:,.0f}円/{max_dd:,.0f}円')})
    elif cur >= max_dd:
        flags.append({'type': 'shk_hard_stop',
                      'detail': f'SHK_UJ 実現DD {cur:,.0f}円 >= {max_dd:,.0f}円(daemon は新規停止のはず)'})
    elif cur >= max_dd * _SHK_DD_WARN_RATIO:
        flags.append({'type': 'shk_dd_warn',
                      'detail': (f'SHK_UJ 実現DD {cur:,.0f}円 >= {max_dd:,.0f}円x'
                                 f'{_SHK_DD_WARN_RATIO:.0%}')})
    return {'n': int(len(g)), 'pnl': round(cum), 'dd_now': round(cur), 'dd_max': round(dd),
            'stop_jpy': max_dd, 'lot': lot,
            'state_hard_stop': ('na(state未同期)' if state_hs is None else state_hs)}


def _yen(x: float) -> str:
    return f'{x / 1e4:+.1f}万' if abs(x) >= 1e4 else f'{x:+,.0f}'


def build_summary(today, stats: dict, mr_ac: dict, shk: dict, hb: dict, flags: list,
                  window_h: int) -> str:
    live_win = sum(s['live']['pnl_win'] for s in stats.values() if 'live' in s)
    n_live_win = sum(s['live']['n_win'] for s in stats.values() if 'live' in s)
    parts = [f'FX {today:%m-%d} 実{window_h}h{_yen(live_win)}円({n_live_win})']
    parts.append(f"MR_AC:{mr_ac.get('stage', '?')}段 n{mr_ac.get('n', 0)} "
                 f"累{_yen(mr_ac.get('net', 0))} DD{mr_ac.get('dd_pct', 0):.1f}%")
    parts.append(f"SHK:n{shk['n']} 累{_yen(shk['pnl'])} DD{shk['dd_now'] / 1e4:.1f}/"
                 f"{shk['stop_jpy'] / 1e4:.0f}万")
    demo = []
    for name, short in (('MR_CC', 'CC'), ('MR_GN', 'GN'), ('MR_NC', 'NC'), ('GTB_UJ', 'GTB')):
        d = stats.get(name, {}).get('demo')
        if d:
            demo.append(f"{short}{_yen(d['pnl_7d'])}({d['n_7d']})")
    parts.append('demo7d ' + ' '.join(demo))
    parts.append(f"HB {hb.get('alive', 0)}/{hb.get('watched', 0)}")
    tail = (f"要確認{len(flags)}件:" + ','.join(sorted({f['type'] for f in flags}))
            if flags else '異常なし・監視継続')
    parts.append(tail)
    return ' | '.join(parts)


def mr_ac_brief(df: pd.DataFrame) -> dict:
    """summary 用の MR_AC live 要約(stage / n / 累計 / 実現DD% of peak_equity_stage)。"""
    stage, state, found = load_mr_state_stage()
    c = cluster_trades(df[df['live'] & (df['magic'] == MR_AC_MAGIC)])
    dd = realized_dd(c['profit'])
    peq = float(state.get('peak_equity_stage', 0) or 0) if found else 0.0
    return {'stage': stage, 'n': int(len(c)), 'net': float(c['profit'].sum()),
            'dd_pct': (dd / peq * 100) if peq > 0 else 0.0}


def main():
    ap = argparse.ArgumentParser(description='日次評価ゲート(JSON出力)')
    ap.add_argument('--days', type=int, default=None,
                    help='集計窓(日)。既定: sync 時刻から1日、sync が日曜なら3日')
    ap.add_argument('--verbose', action='store_true', help='各スクリプトの生出力を同梱')
    args = ap.parse_args()

    flags, raw = [], {}
    now_jst = datetime.now(JST)
    today = now_jst.date()

    hb_data = {}
    try:
        hb_data = load_heartbeat()
    except Exception as e:
        flags.append({'type': 'script_error', 'detail': f'heartbeat.json: {e!r}'})
    ref = sync_ref_time(hb_data)
    hb = check_heartbeats(hb_data, ref, now_jst, flags)
    ref = ref or now_jst
    start = window_start(ref, args.days)
    window_h = int(round((ref - start).total_seconds() / 3600))

    # ── 1) 補助スクリプト ──
    rc, out, err = run_script(['optimizer/daily_step1.py'])
    raw['daily_step1'] = out
    if rc != 0:
        flags.append({'type': 'script_error', 'detail': f'daily_step1 rc={rc}: {err.strip()[-300:]}'})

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

    # バスケット・キルスイッチ(strategy_spec.md§16): AUDCAD+CADCHF 合算のバックストップ
    mr_basket = None
    rc, out, err = run_script(['optimizer/mr_forward_review.py', '--json', '--basket'])
    raw['mr_forward_review_BASKET'] = out
    try:
        if rc != 0:
            raise RuntimeError(f'rc={rc}: {err.strip()[-300:]}')
        mr_basket = json.loads(out)
    except Exception as e:
        flags.append({'type': 'script_error', 'detail': f'mr_forward_review BASKET {e}'})

    # ── 2) history.csv: LIVE 逸脱 / 戦略別成績 / SHK_UJ DD ──
    stats, shk, mr_ac = {}, {'n': 0, 'pnl': 0, 'dd_now': 0, 'stop_jpy': 0}, {}
    try:
        df = load_history()
        check_live(df, start, flags)
        check_grid_live_new_entries(df, flags)
        stats = strategy_stats(df, start, ref)
        shk = check_shk_live(df, flags)
        mr_ac = mr_ac_brief(df)
    except Exception as e:
        flags.append({'type': 'script_error', 'detail': f'history.csv解析: {e!r}'})
    margin = check_margin_snapshot(start, flags)
    mr_ac_txt = check_mr_ac_stage(flags)

    # ── 3) MR_AC / MR_CC / BASKET キルスイッチ ──
    kill_ctx = {}
    for pair, label in MR_PAIRS.items():
        mr = mrs.get(pair)
        if mr is None or mr.get('n', 0) == 0:
            kill_ctx[label] = 'NA' if mr is None else '待機'
            continue
        kill_ctx[label] = (f"全口座n{mr['n']} PF{float(mr['pf']):.2f} 12moPF{float(mr['pf_12mo']):.2f} "
                           f"DD{float(mr['max_dd'])/1e4:.1f}万/MC95 {float(mr['mc95_jpy'])/1e4:.0f}万")
        kill = mr.get('kill', {})
        if kill.get('TRIGGER'):
            why = [k for k in ('pf12_lt_1', 'dd_gt_mc95') if kill.get(k)]
            flags.append({'type': 'mr_kill',
                          'detail': f"{label} キルスイッチ {','.join(why)} "
                                    f"12moPF={float(mr['pf_12mo']):.2f} "
                                    f"maxDD={float(mr['max_dd']):,.0f}/MC95={float(mr['mc95_jpy']):,.0f}円"})

    if mr_basket is not None and mr_basket.get('n', 0) > 0:
        kill_ctx['BASKET'] = (f"n{mr_basket['n']} PF{float(mr_basket['pf']):.2f} "
                              f"DD{float(mr_basket['max_dd'])/1e4:.1f}万")
        bkill = mr_basket.get('kill', {})
        if bkill.get('TRIGGER'):
            why = [k for k in ('pf12_lt_1', 'dd_gt_mc95') if bkill.get(k)]
            flags.append({'type': 'mr_kill',
                          'detail': f"BASKET(AUDCAD+CADCHF) キルスイッチ {','.join(why)} "
                                    f"12moPF={float(mr_basket['pf_12mo']):.2f} "
                                    f"maxDD={float(mr_basket['max_dd']):,.0f}/"
                                    f"basket_req_cap_99={float(mr_basket['mc95_jpy']):,.0f}円"})

    summary = build_summary(today, stats, mr_ac, shk, hb, flags, window_h)

    result = {
        'date': str(today),
        'flags': flags,
        'summary': summary,
        'context': {'window_jst': f'{start:%m-%d %H:%M} - {ref:%m-%d %H:%M}',
                    'margin_level': margin, 'heartbeat': hb,
                    'mr_ac_live': mr_ac_txt, 'shk_uj_live': shk,
                    'mr_kill_review': kill_ctx, 'strategies': stats},
    }
    if args.verbose:
        result['raw'] = raw
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
