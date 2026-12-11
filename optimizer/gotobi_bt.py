"""
gotobi_bt.py - USDJPY gotobi (Tokyo fix flow) BT on Dukascopy 1m bid/ask  (2026-12-11)

Rule (vps/gotobi_monitor.py): on gotobi days (5/10/15/20/25 + month end, moved back to
the previous JP business day; JP holidays, Dec 31, Jan 1-3 off)
  buy 08:00 JST (ask) -> sell at SWITCH (bid) and open a short (bid) -> buy back 11:00 JST (ask).
Fills: 1m bar OPEN of the given minute, real bid/ask + `slip` pips per leg.
Split: IS 2016-2021 / OOS 2022-2026. Data (branch data/dukas-1h-crosses, not main):
  data/USDJPY_1m_bid_<YYYY>.csv.gz, data/USDJPY_1m_ask_<YYYY>.csv.gz (UTC naive, open-time label).
Needs: pip install holidays
Report: optimizer/results/gotobi/report.md

Run: python optimizer/gotobi_bt.py [--switch 54] [--slip 0.3]
"""
import argparse
import glob
from pathlib import Path
import numpy as np
import pandas as pd
import holidays

DATA = Path(__file__).resolve().parent.parent / 'data'


def load(side):
    parts = []
    for f in sorted(glob.glob(str(DATA / ('USDJPY_1m_%s_*.csv.gz' % side)))):
        x = pd.read_csv(f, parse_dates=['datetime'])
        parts.append(x[x.datetime.dt.hour.isin([22, 23, 0, 1, 2, 3])])
    return pd.concat(parts).drop_duplicates('datetime').set_index('datetime').sort_index().open


def gotobi_days(start, end):
    jh = holidays.Japan(years=range(start.year, end.year + 2))
    bds = pd.DatetimeIndex([d for d in pd.bdate_range(start, end + pd.Timedelta(days=40))
                            if d not in jh and not (d.month == 1 and d.day <= 3)
                            and not (d.month == 12 and d.day == 31)])
    out = set()
    for p in pd.period_range(start, end, freq='M'):
        last = p.days_in_month
        for dd in sorted({5, 10, 15, 20, 25, last}):
            c = bds[bds <= pd.Timestamp(p.year, p.month, dd)]
            if len(c) and c[-1].month == p.month:
                out.add(c[-1])
    return pd.DatetimeIndex(sorted(d for d in out if start <= d <= end))


def pf(x):
    x = np.asarray(x); x = x[~np.isnan(x)]
    g = x[x > 0].sum(); l = -x[x < 0].sum()
    return round(g / l, 2) if l > 0 else np.nan


def run(bo, ao, days, a=-60, f=54, b=120, slip=0.3):
    """Minutes are offsets from 09:00 JST (= 00:00 UTC of the same date)."""
    px = lambda s, m: s.reindex(days + pd.to_timedelta(m, 'min')).values
    L = pd.Series((px(bo, f) - px(ao, a)) * 100 - slip, index=days)
    S = pd.Series((px(bo, f) - px(ao, b)) * 100 - slip, index=days)
    C = L.fillna(0) + S.fillna(0)
    return C[L.notna() | S.notna()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--switch', type=int, default=54, help='switch minute past 09:00 JST')
    ap.add_argument('--slip', type=float, default=0.3)
    args = ap.parse_args()
    bo, ao = load('bid'), load('ask')
    G = gotobi_days(pd.Timestamp('2016-01-04'), bo.index.max().normalize() - pd.Timedelta(days=1))
    C = run(bo, ao, G, f=args.switch, slip=args.slip)
    IS, OOS = C[C.index.year <= 2021], C[C.index.year >= 2022]
    print('switch 09:%02d slip %.1f  IS n%d PF%s | OOS n%d PF%s sum%.0f' %
          (args.switch, args.slip, len(IS), pf(IS), len(OOS), pf(OOS), OOS.sum()))
    print('yearly PF', {y: pf(C[C.index.year == y]) for y in sorted(set(C.index.year))})
    print('switch-minute sensitivity (OOS PF):',
          {f: pf(run(bo, ao, G, f=f, slip=args.slip).loc['2022':]) for f in range(50, 61)})


if __name__ == '__main__':
    main()
