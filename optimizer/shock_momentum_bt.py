"""
shock_momentum_bt.py - USDJPY shock momentum (post-shock continuation) BT  (2026-12-11)

Signal: rw = close(i) - close(i-12) on 5m bars (60-min move);
        sigma = std of hourly returns (5m bars at :55, i.e. H1 close-to-close) over the
        prior 20 days (480 obs, min 240), lagged one 5m bar (no lookahead).
        |rw / sigma| >= k -> enter at next 5m bar open in the direction of rw.
Exit  : time exit after `hold` 5m bars (48 = 4h); optional SL = slm * |rw|.
Cool  : one event per 288 bars (24h). Window must be gap-free (<= 70 min).
Split : IS 2016-2021 frozen / OOS 2022-2026. Data: data/USDJPY_5m_10y.csv.gz (UTC, open-time label).
Adopted: k=6, hold 4h, SL 2.0 (catastrophe stop; = no-SL result) (vps/shock_monitor.py). Report: optimizer/results/shock_momentum/report.md

Run: python optimizer/shock_momentum_bt.py [--pair USDJPY] [--mc]
"""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd

DATA = Path(__file__).resolve().parent.parent / 'data'


def load5(pair):
    df = pd.read_csv(DATA / (pair + '_5m_10y.csv.gz'), parse_dates=['datetime']).set_index('datetime')
    df = df.sort_index()
    return df[~df.index.duplicated()]


def pf(s):
    g = s[s > 0].sum(); l = -s[s < 0].sum()
    return g / l if l > 0 else np.inf


def events(df, k, hold=48, slm=None, cost=3.0, pip=0.01, win=12, cool=288):
    c = df.close.values; o = df.open.values; hi = df.high.values; lo = df.low.values; ix = df.index
    rw = df.close - df.close.shift(win)
    hr = rw[ix.minute == 55]
    sig = hr.rolling(480, min_periods=240).std().reindex(ix, method='ffill').shift(1).values
    z = rw.values / sig
    out = []; last = -10**9
    for i in np.where(np.abs(z) >= k)[0]:
        if i - last < cool or i + 1 + hold >= len(c):
            continue
        if ix[i] - ix[i - win] > pd.Timedelta(minutes=5 * win + 10):
            continue
        last = i; j = i + 1; s = np.sign(rw.iloc[i]); e = o[j]; px = c[j + hold - 1]
        if slm:
            sl = e - s * slm * abs(rw.iloc[i])
            for t in range(j, j + hold):
                if (s > 0 and lo[t] <= sl) or (s < 0 and hi[t] >= sl):
                    px = sl
                    break
        out.append((ix[i], z[i], s * (px - e) / pip - cost))
    return pd.DataFrame(out, columns=['t', 'z', 'pnl']).set_index('t')


def mc(E, months=12, n=20000, block=3, seed=1):
    m = E.pnl.groupby(E.index.to_period('M')).sum()
    m = m.reindex(pd.period_range(E.index.min().to_period('M'), E.index.max().to_period('M'), freq='M'),
                  fill_value=0).values
    rng = np.random.default_rng(seed)
    st = rng.integers(0, len(m) - block + 1, (n, months // block))
    sims = np.stack([np.concatenate([m[s:s + block] for s in row]) for row in st])
    tot = sims.sum(1); cum = np.cumsum(sims, 1)
    dd = (np.maximum.accumulate(np.maximum(cum, 0), 1) - cum).max(1)
    return tot.mean(), (tot < 0).mean(), np.percentile(dd, 95), np.percentile(dd, 99)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pair', default='USDJPY')
    ap.add_argument('--mc', action='store_true')
    a = ap.parse_args()
    df = load5(a.pair)
    print('k  hold  cost  IS(n/PF/PFx3)  OOS(n/PF/PFx3)  OOSminYrPF')
    for k in (5, 6, 7, 8):
        for hold in (36, 48, 72):
            for cost in (2.0, 4.0):
                E = events(df, k, hold, cost=cost)
                a_ = E[E.index.year <= 2021].pnl; b_ = E[E.index.year >= 2022].pnl
                yr = b_.groupby(b_.index.year).apply(pf)
                print('%d  %4.1fh %3.0f  %3d/%.2f/%.2f  %3d/%.2f/%.2f  %.2f' % (
                    k, hold / 12, cost, len(a_), pf(a_), pf(a_.sort_values().iloc[:-3]),
                    len(b_), pf(b_), pf(b_.sort_values().iloc[:-3]), yr.min()))
    for slm in (None, 1.0, 2.0):
        E = events(df, 6, 48, slm=slm, cost=3.0)
        print('k6 h4 cost3 SL%s: IS PF%.2f OOS PF%.2f yearly %s' % (
            slm, pf(E[E.index.year <= 2021].pnl), pf(E[E.index.year >= 2022].pnl),
            E.pnl.groupby(E.index.year).sum().round(0).astype(int).to_dict()))
        if a.mc:
            print('  MC 12mo mean %.0f P(loss) %.2f DD95 %.0f DD99 %.0f pips' % mc(E))


if __name__ == '__main__':
    main()
