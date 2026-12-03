"""
mr_ac_weekly_report.py - MR_AC (AUDCAD magic=20260050) weekly summary report.

Outputs: live PF / weekly PnL / peak DD / demo comparison ratio.
Run from the repo root after sync_history.py has pushed the latest history.csv:

    python optimizer/mr_ac_weekly_report.py
    python optimizer/mr_ac_weekly_report.py --json
    python optimizer/mr_ac_weekly_report.py --weeks 4   # last N weeks detail
"""

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HISTORY_CSV = Path(__file__).parent / 'history.csv'
JST = timezone(timedelta(hours=9))

MAGIC_AC   = 20260050
SYMBOL_AC  = 'AUDCAD'
LIVE_BROKER = 'oanda_live'
DEMO_BROKERS = ('axiory', 'exness')

# Reference values (from mr_forward_review demo forward-test; update monthly).
# Used to compute demo comparison ratio for deviation check.
DEMO_AVG_TRADE_PNL  = 2000.0   # JPY per cluster at lot_scale=1.0
DEMO_PF_REF         = 2.88
LIVE_LOT_SCALE      = 0.1      # current live lot scale (stage A)

# Stage hard-stop DD thresholds (% of peak equity at stage start).
STAGE_HARD_STOP = {'A': 0.10, 'B': 0.20, 'C': 0.28}
STAGE_DEMOTE_TRADES = 30
STAGE_DEV_RATIO     = 0.50


def _load_history() -> pd.DataFrame:
    if not HISTORY_CSV.exists():
        return pd.DataFrame()
    df = pd.read_csv(HISTORY_CSV)
    if df.empty:
        return df
    for col in ('open_time', 'close_time'):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], utc=True, errors='coerce')
    return df


def _filter_mr_ac(df: pd.DataFrame, broker_filter=None) -> pd.DataFrame:
    if df.empty:
        return df
    mask = (df['magic'] == MAGIC_AC) & (df['symbol'] == SYMBOL_AC)
    if broker_filter:
        mask &= df['broker'].isin(broker_filter if isinstance(broker_filter, (list, tuple))
                                   else [broker_filter])
    return df[mask].copy()


def _cluster_exits(df: pd.DataFrame, cluster_gap_min: int = 10) -> pd.DataFrame:
    """Aggregate leg-level closes into clusters (same broker/symbol/side within gap)."""
    if df.empty or 'close_time' not in df.columns:
        return pd.DataFrame()
    df = df.sort_values('close_time').reset_index(drop=True)
    df['side'] = df['type'].map({0: 'long', 1: 'short'}).fillna('?')
    df['ckey'] = df['broker'].astype(str) + '|' + df['symbol'].astype(str) + '|' + df['side']
    rows = []
    for key, grp in df.groupby('ckey', sort=False):
        grp = grp.sort_values('close_time').reset_index(drop=True)
        cluster_id = 0
        prev_t = None
        for _, row in grp.iterrows():
            ct = row['close_time']
            if prev_t is None or (ct - prev_t).total_seconds() > cluster_gap_min * 60:
                cluster_id += 1
            rows.append({**row.to_dict(), 'cluster_id': cluster_id, 'ckey': key})
            prev_t = ct
    if not rows:
        return pd.DataFrame()
    leg_df = pd.DataFrame(rows)
    agg = (leg_df.groupby(['ckey', 'cluster_id'], sort=False)
           .agg(
               broker=('broker', 'first'),
               symbol=('symbol', 'first'),
               side=('side', 'first'),
               close_time=('close_time', 'max'),
               open_time=('open_time', 'min'),
               profit=('profit', 'sum'),
               legs=('profit', 'count'),
           ).reset_index(drop=True))
    return agg


def _week_pnl(clusters: pd.DataFrame, n_weeks: int = 8) -> pd.DataFrame:
    """Return weekly realized PnL for the last n_weeks."""
    if clusters.empty or 'close_time' not in clusters.columns:
        return pd.DataFrame(columns=['week', 'pnl', 'n'])
    c = clusters.copy()
    c['week'] = c['close_time'].dt.to_period('W').astype(str)
    w = (c.groupby('week')
         .agg(pnl=('profit', 'sum'), n=('profit', 'count'))
         .reset_index()
         .sort_values('week')
         .tail(n_weeks))
    return w


def _peak_dd(clusters: pd.DataFrame) -> tuple:
    """Return (max_dd_jpy, peak_pnl) from cumulative realized PnL curve."""
    if clusters.empty:
        return 0.0, 0.0
    c = clusters.sort_values('close_time')
    cum = c['profit'].cumsum().values
    peak = np.maximum.accumulate(cum)
    dd = peak - cum
    return float(dd.max()), float(peak.max())


def build_report(n_weeks: int = 8) -> dict:
    df = _load_history()
    if df.empty:
        return {'error': 'history.csv empty or missing'}

    live_legs  = _filter_mr_ac(df, LIVE_BROKER)
    demo_legs  = _filter_mr_ac(df, list(DEMO_BROKERS))

    live_cl  = _cluster_exits(live_legs)
    demo_cl  = _cluster_exits(demo_legs)

    # ── Live stats ──
    n_live = len(live_cl)
    if n_live > 0:
        wins   = (live_cl['profit'] > 0).sum()
        losses = (live_cl['profit'] <= 0).sum()
        gross_win  = live_cl.loc[live_cl['profit'] > 0, 'profit'].sum()
        gross_loss = live_cl.loc[live_cl['profit'] <= 0, 'profit'].sum()
        live_pf  = (gross_win / abs(gross_loss)) if gross_loss < 0 else float('inf')
        live_net = float(live_cl['profit'].sum())
        live_avg = live_net / n_live
        live_wr  = wins / n_live
    else:
        live_pf = live_net = live_avg = live_wr = 0.0

    max_dd, peak = _peak_dd(live_cl)

    # ── Weekly PnL ──
    weekly = _week_pnl(live_cl, n_weeks)
    last_week_pnl = float(weekly['pnl'].iloc[-1]) if not weekly.empty else 0.0
    last8w_pnl    = float(weekly['pnl'].sum()) if not weekly.empty else 0.0

    # ── Demo stats for comparison ──
    n_demo = len(demo_cl)
    demo_avg = (float(demo_cl['profit'].sum()) / n_demo) if n_demo > 0 else 0.0

    # demo ratio: live avg vs demo avg scaled to live lot
    demo_avg_scaled = DEMO_AVG_TRADE_PNL * LIVE_LOT_SCALE
    demo_ratio = (live_avg / demo_avg_scaled) if demo_avg_scaled > 0 else None

    # ── Demotion / deviation signals ──
    signals = []
    if len(weekly) >= 8 and last8w_pnl < 0:
        signals.append('DEMOTE:8w_pnl_negative(%.0f JPY)' % last8w_pnl)
    if n_live >= STAGE_DEMOTE_TRADES:
        if live_pf < 1.0:
            signals.append('DEMOTE:live_pf<1.0(%.2f n=%d)' % (live_pf, n_live))
        if demo_ratio is not None and demo_ratio < STAGE_DEV_RATIO:
            signals.append('DEVIATION:live/demo_ratio=%.2f(<%.0f%%)' %
                           (demo_ratio, STAGE_DEV_RATIO * 100))

    return {
        'generated_jst': datetime.now(JST).strftime('%Y-%m-%d %H:%M JST'),
        'live_broker': LIVE_BROKER,
        'live_lot_scale': LIVE_LOT_SCALE,
        'n_live_clusters': n_live,
        'live_pf': round(live_pf, 3),
        'live_wr': round(live_wr, 3),
        'live_net_jpy': round(live_net),
        'live_avg_per_trade': round(live_avg),
        'last_week_pnl_jpy': round(last_week_pnl),
        'last_8w_pnl_jpy': round(last8w_pnl),
        'peak_dd_jpy': round(max_dd),
        'peak_pnl_jpy': round(peak),
        'n_demo_clusters': n_demo,
        'demo_avg_per_trade': round(demo_avg),
        'demo_avg_scaled': round(demo_avg_scaled),
        'demo_ratio': round(demo_ratio, 3) if demo_ratio is not None else None,
        'weekly_detail': weekly.to_dict(orient='records'),
        'signals': signals,
    }


def print_report(r: dict) -> None:
    print('=' * 60)
    print('MR_AC OANDA live weekly report  ' + r.get('generated_jst', ''))
    print('lot_scale=%.2f  broker=%s' % (r['live_lot_scale'], r['live_broker']))
    print('-' * 60)
    print('Live  n=%d  PF=%.2f  WR=%.0f%%  net=%.0f JPY' %
          (r['n_live_clusters'], r['live_pf'], r['live_wr'] * 100, r['live_net_jpy']))
    print('Last week  %.0f JPY  |  Last 8w  %.0f JPY' %
          (r['last_week_pnl_jpy'], r['last_8w_pnl_jpy']))
    print('Peak DD  %.0f JPY  (peak equity pnl %.0f JPY)' %
          (r['peak_dd_jpy'], r['peak_pnl_jpy']))
    print('Demo ratio  %.2f  (live avg %.0f / demo_scaled %.0f JPY)' %
          (r['demo_ratio'] if r['demo_ratio'] is not None else 0,
           r['live_avg_per_trade'], r['demo_avg_scaled']))
    if r['signals']:
        print('SIGNALS: ' + ' | '.join(r['signals']))
    else:
        print('signals: none')
    if r.get('weekly_detail'):
        print('\nWeekly breakdown:')
        for w in r['weekly_detail']:
            print('  %s  pnl=%.0f  n=%d' % (w['week'], w['pnl'], w['n']))
    print('=' * 60)


def main():
    ap = argparse.ArgumentParser(description='MR_AC OANDA live weekly report')
    ap.add_argument('--json', action='store_true', help='machine-readable JSON output')
    ap.add_argument('--weeks', type=int, default=8, help='weekly detail rows')
    args = ap.parse_args()
    r = build_report(n_weeks=args.weeks)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, default=str))
    else:
        print_report(r)


if __name__ == '__main__':
    main()
