"""
event_bt.py - USDJPY event strategies (2026-12-05).

A: US CPI / NFP / FOMC / BOJ. At t0+N min (N=5/10/15), if |close(t0+N) - close(t0-1)| > k*ATR
   (k=1.0/1.5/2.0, ATR = H1 ATR14 of the last completed bar before t0), enter in the same
   direction. Exit after hold (1/2/4h) or SL = 1.5*ATR.
B: 60-min move > m*sigma (m=3/4; sigma = std of H1 returns over prior 480 H1 bars). After the
   shock, wait (max 6h) until the 30-min average M5 range <= 0.5 x the range in the 30 min that
   ended at the shock, then enter against the shock. Exit after hold (4/12/24/48h) or
   SL = 1.5*ATR(H1).

Price   : Dukascopy USDJPY 1m BID (data/USDJPY_1m_dukas.csv + data/USDJPY_1m_dukas_ext.csv).
          MT5 OANDA M5 matched in the overlap (server time = NY + 7h), median |diff| 0.2 sen.
Cost    : per trade (S_entry + S_exit)/2 + 2 * SLIP (SLIP = 1.0 pip, entry and exit).
          S_normal = OANDA MT5 M5 spread median by UTC hour (data/USDJPY_M5_oanda.csv).
          S_event  = assumed (judge 2.0 pips; sensitivity 0.4/1.0/3.0). The MT5 bar spread is
          the bar minimum and shows no widening at releases, so it cannot give event spreads.
          B uses S_event when entry is within [-5, +30] min of a calendar event.
Calendar: optimizer/econ_calendar/ff_calendar_utc.csv ((12) calendar, FF, to 2025-04-07) for
          dates < 2025-04-01; events_official_2025_2026.csv (BLS / Fed / BOJ sites) after.
          Times: CPI/NFP 08:30 ET, FOMC 14:00 ET. BOJ time is not fixed: t0 = minute with the
          largest |1m return| between 02:00 and 07:00 UTC on the decision day.
Periods : IS 2024-04-01..2025-06-30 / OOS 2025-07-01..2026-11-30 (by entry time).
Grid    : v8 confirmed 4 (optimizer/grid_news_filter_bt.py V8, REL_REQCAP weights, real
          Dukascopy spread) realized PnL by exit day. Daily Pearson over 2024-04-01..2026-11-30
          business days, zero-filled.

Run: ../../.venv_dukas/bin/python -B event_bt.py
Out: results/usdjpy_event_2026_12/
"""
import sys
import zoneinfo
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / 'data'
OUT = ROOT / 'results' / 'usdjpy_event_2026_12'
OUT.mkdir(parents=True, exist_ok=True)
CACHE = OUT / 'cache'
CACHE.mkdir(exist_ok=True)

PIP = 0.01
SLIP = 1.0
S_EVT_JUDGE = 2.0
S_EVT_SENS = [0.4, 1.0, 2.0, 3.0]
SL_ATR = 1.5
IS = (pd.Timestamp('2024-04-01'), pd.Timestamp('2025-07-01'))
OOS = (pd.Timestamp('2025-07-01'), pd.Timestamp('2026-12-01'))
NY = zoneinfo.ZoneInfo('America/New_York')

CRIT = {'is_pf': 1.3, 'is_sh': 0.8, 'is_n': 30, 'oos_pf': 1.1, 'oos_sh': 0.5, 'corr': 0.2}


# ---------------------------------------------------------------- data
def load_1m():
    f = CACHE / 'usdjpy_1m.pkl'
    if f.exists():
        return pd.read_pickle(f)
    a = pd.read_csv(DATA / 'USDJPY_1m_dukas.csv', parse_dates=['datetime'])
    b = pd.read_csv(DATA / 'USDJPY_1m_dukas_ext.csv', parse_dates=['datetime'])
    m = pd.concat([a, b]).drop_duplicates('datetime').set_index('datetime').sort_index()
    m = m.loc['2024-02-01':, ['open', 'high', 'low', 'close']]
    m.to_pickle(f)
    return m


def h1_atr(m1):
    h = m1.resample('1h', label='left', closed='left').agg(
        {'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last'}).dropna()
    pc = h['close'].shift(1)
    tr = pd.concat([h['high'] - h['low'], (h['high'] - pc).abs(), (h['low'] - pc).abs()], axis=1).max(axis=1)
    h['atr'] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    h['ret'] = h['close'].diff()
    h['sigma'] = h['ret'].rolling(480, min_periods=400).std()
    # value usable at time t = bar that CLOSED at or before t -> index by bar close time
    h.index = h.index + pd.Timedelta(hours=1)
    return h


def asof(h, col, t):
    i = h.index.searchsorted(t, side='right') - 1
    return float(h[col].iloc[i]) if i >= 0 else np.nan


def oanda_hour_spread():
    o = pd.read_csv(DATA / 'USDJPY_M5_oanda.csv', parse_dates=['time']).set_index('time')
    loc = (o.index - pd.Timedelta(hours=7)).tz_localize(NY, ambiguous='NaT', nonexistent='NaT')
    o.index = loc.tz_convert('UTC').tz_localize(None)
    o = o[o.index.notna()]
    med = (o['spread'] / 10.0).groupby(o.index.hour).median()      # points -> pips
    return med.reindex(range(24)).fillna(med.median()).to_dict()


# ---------------------------------------------------------------- calendar
def et_to_utc(date, hhmm):
    t = pd.Timestamp(f'{date} {hhmm}').tz_localize(NY)
    return t.tz_convert('UTC').tz_localize(None)


def build_calendar(m1):
    ff = pd.read_csv(ROOT / 'optimizer' / 'econ_calendar' / 'ff_calendar_utc.csv', parse_dates=['datetime_utc'])
    ff = ff[(ff.datetime_utc >= '2024-03-25') & (ff.datetime_utc < '2025-04-01')]
    rows = []
    pick = [('CPI', 'USD', 'CPI m/m'), ('NFP', 'USD', 'Non-Farm Employment Change'),
            ('FOMC', 'USD', 'FOMC Statement'), ('BOJ', 'JPY', 'BOJ Policy Rate')]
    for typ, ccy, ev in pick:
        x = ff[(ff.currency == ccy) & (ff.event == ev)]
        rows += [(typ, d.date().isoformat(), 'FF(12)') for d in x.datetime_utc]
    off = pd.read_csv(HERE / 'events_official_2025_2026.csv')
    off = off[off.date >= '2025-04-01']
    rows += list(off[['type', 'date', 'source']].itertuples(index=False, name=None))
    cal = pd.DataFrame(rows, columns=['type', 'date', 'source']).drop_duplicates(['type', 'date'])
    t0 = []
    for typ, date in zip(cal.type, cal.date):
        if typ in ('CPI', 'NFP'):
            t0.append(et_to_utc(date, '08:30'))
        elif typ == 'FOMC':
            t0.append(et_to_utc(date, '14:00'))
        else:
            w = m1.loc[f'{date} 02:00':f'{date} 06:59']
            if len(w) < 200:
                t0.append(pd.NaT)
                continue
            r = (w['close'] - w['close'].shift(1)).abs()
            t0.append(r.idxmax())        # minute whose close carries the jump
    cal['t0'] = t0
    return cal.sort_values('t0').reset_index(drop=True)


# ---------------------------------------------------------------- trade sim
def simulate(m1, t_entry, direction, entry_px, sl_dist, hold):
    """BID path. Returns (exit_time, exit_px, reason). SL on intrabar extremes, gap -> open."""
    end = t_entry + hold
    p = m1.loc[t_entry + pd.Timedelta(minutes=1):end]
    sl = entry_px - direction * sl_dist
    if len(p):
        if direction > 0:
            hit = p['low'].to_numpy() <= sl
        else:
            hit = p['high'].to_numpy() >= sl
        if hit.any():
            j = int(np.argmax(hit))
            o = float(p['open'].iloc[j])
            px = min(o, sl) if direction > 0 else max(o, sl)
            return p.index[j], px, 'SL'
        return p.index[-1], float(p['close'].iloc[-1]), 'TIME'
    return t_entry, entry_px, 'NODATA'


def px_at(m1, t):
    """close of the 1m bar that ends at t (bar labelled t-1min)."""
    i = m1.index.searchsorted(t - pd.Timedelta(minutes=1), side='right') - 1
    if i < 0 or m1.index[i] < t - pd.Timedelta(minutes=6):
        return np.nan
    return float(m1['close'].iloc[i])


def strat_a(m1, h, cal, hs):
    out = []
    for ev in cal.itertuples():
        if pd.isna(ev.t0):
            continue
        t0 = ev.t0
        atr = asof(h, 'atr', t0)
        pre = px_at(m1, t0)
        for N in (5, 10, 15):
            te = t0 + pd.Timedelta(minutes=N)
            px = px_at(m1, te)
            if np.isnan(px) or np.isnan(pre) or np.isnan(atr):
                continue
            mv = px - pre
            for k in (1.0, 1.5, 2.0):
                if abs(mv) <= k * atr:
                    continue
                d = 1 if mv > 0 else -1
                for hold_h in (1, 2, 4):
                    tx, xp, why = simulate(m1, te, d, px, SL_ATR * atr, pd.Timedelta(hours=hold_h))
                    out.append({'cfg': f'A_N{N}_k{k}_h{hold_h}', 'type': ev.type, 'entry': te, 'exit': tx,
                                'dir': d, 'gross': d * (xp - px) / PIP, 'reason': why,
                                's_exit': hs[tx.hour], 'evt_entry': True,
                                'move_atr': abs(mv) / atr, 'atr_pips': atr / PIP})
    return pd.DataFrame(out)


def strat_b(m1, h, cal, hs):
    m5 = m1.resample('5min', label='right', closed='left').agg(
        {'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last'}).dropna()
    rng = (m5['high'] - m5['low'])
    rng30 = rng.rolling(6).mean()
    c = m5['close']
    c60 = c.reindex(m5.index - pd.Timedelta(minutes=60)).to_numpy()
    ret60 = c.to_numpy() - c60
    sig = h['sigma'].reindex(m5.index, method='ffill').to_numpy()
    atr = h['atr'].reindex(m5.index, method='ffill').to_numpy()
    ev_t = cal['t0'].dropna().sort_values().to_numpy()
    idx = m5.index
    out = []
    for mult in (3, 4):
        z = np.abs(ret60) / sig
        cand = np.where(z > mult)[0]
        for hold_h in (4, 12, 24, 48):
            busy_until = pd.Timestamp('1900-01-01')
            last_shock = pd.Timestamp('1900-01-01')
            for i in cand:
                ts = idx[i]
                if ts <= busy_until or ts - last_shock < pd.Timedelta(hours=6):
                    continue
                last_shock = ts
                d_shock = 1 if ret60[i] > 0 else -1
                ref = rng30.iloc[i]
                j_end = idx.searchsorted(ts + pd.Timedelta(hours=6), side='right')
                entry_j = None
                for j in range(i + 6, min(j_end, len(idx))):
                    if idx[j] - idx[j - 6] > pd.Timedelta(minutes=35):     # gap (weekend etc.)
                        break
                    if rng30.iloc[j] <= 0.5 * ref:
                        entry_j = j
                        break
                if entry_j is None:
                    continue
                te = idx[entry_j]
                px = float(c.iloc[entry_j])
                d = -d_shock
                k = np.searchsorted(ev_t, np.datetime64(te + pd.Timedelta(minutes=5)), side='right') - 1
                near_evt = k >= 0 and (te - pd.Timestamp(ev_t[k])) <= pd.Timedelta(minutes=30)
                tx, xp, why = simulate(m1, te, d, px, SL_ATR * atr[entry_j], pd.Timedelta(hours=hold_h))
                busy_until = tx
                out.append({'cfg': f'B_s{mult}_h{hold_h}', 'type': 'shock', 'entry': te, 'exit': tx,
                            'dir': d, 'gross': d * (xp - px) / PIP, 'reason': why,
                            's_exit': hs[tx.hour], 'evt_entry': bool(near_evt),
                            's_entry_norm': hs[te.hour], 'move_atr': abs(ret60[i]) / atr[entry_j],
                            'atr_pips': atr[entry_j] / PIP, 'shock_t': ts,
                            'wait_min': (te - ts).total_seconds() / 60})
    return pd.DataFrame(out)


def net(tr, hs, s_evt):
    s_in = np.where(tr['evt_entry'], s_evt,
                    tr['s_entry_norm'] if 's_entry_norm' in tr else np.nan)
    s_in = np.where(np.isnan(s_in.astype(float)), s_evt, s_in)
    return tr['gross'] - (s_in + tr['s_exit']) / 2.0 - 2 * SLIP


# ---------------------------------------------------------------- metrics
def metrics(t, lo, hi, days):
    x = t[(t['entry'] >= lo) & (t['entry'] < hi)]
    n = len(x)
    if n == 0:
        return {'n': 0, 'pf': np.nan, 'wr': np.nan, 'avg': np.nan, 'sh': np.nan, 'dd': np.nan}
    g = x.loc[x['net'] > 0, 'net'].sum()
    l = -x.loc[x['net'] < 0, 'net'].sum()
    dd_days = days[(days >= lo) & (days < hi)]
    daily = x.groupby(x['exit'].dt.normalize())['net'].sum().reindex(dd_days, fill_value=0.0)
    sh = daily.mean() / daily.std() * np.sqrt(252) if daily.std() > 0 else np.nan
    eq = x.sort_values('exit')['net'].cumsum()
    dd = float((eq.cummax().clip(lower=0) - eq).max())
    return {'n': n, 'pf': g / l if l > 0 else np.inf, 'wr': (x['net'] > 0).mean(),
            'avg': x['net'].mean(), 'sh': sh, 'dd': dd}


def grid_daily():
    f = CACHE / 'grid_v8_legs.pkl'
    if f.exists():
        lf = pd.read_pickle(f)
    else:
        sys.path.insert(0, str(ROOT / 'optimizer'))
        import grid_news_filter_bt as NF
        frames = {p: NF.legs_frame(p, NF.run(p)) for p in NF.V8}
        lf = NF.basket(frames)
        lf.to_pickle(f)
    lf['exit'] = pd.to_datetime(lf['exit'], utc=True).dt.tz_localize(None)
    return lf.groupby(lf['exit'].dt.normalize())['pnl'].sum(), lf['exit'].max()


def main():
    m1 = load_1m()
    h = h1_atr(m1)
    hs = oanda_hour_spread()
    cal = build_calendar(m1)
    cal.to_csv(OUT / 'calendar_used.csv', index=False)
    print('events', cal.groupby('type').size().to_dict(), 'NaT', int(cal.t0.isna().sum()))
    ta = strat_a(m1, h, cal, hs)
    tb = strat_b(m1, h, cal, hs)
    trades = pd.concat([ta, tb], ignore_index=True)
    trades = trades[(trades['entry'] >= IS[0]) & (trades['entry'] < OOS[1])]
    days = pd.bdate_range(IS[0], OOS[1] - pd.Timedelta(days=1))
    gd, gend = grid_daily()
    corr_hi = min(OOS[1], gend.normalize())
    gdd = gd.reindex(days, fill_value=0.0)

    rows, sens = [], []
    for cfg, t in trades.groupby('cfg', sort=False):
        t = t.copy()
        for s in S_EVT_SENS:
            t['net'] = net(t, hs, s)
            mi, mo = metrics(t, *IS, days), metrics(t, *OOS, days)
            sens.append({'cfg': cfg, 's_evt': s, 'is_pf': mi['pf'], 'is_sh': mi['sh'],
                         'oos_pf': mo['pf'], 'oos_sh': mo['sh']})
        t['net'] = net(t, hs, S_EVT_JUDGE)
        mi, mo = metrics(t, *IS, days), metrics(t, *OOS, days)
        sd = t.groupby(t['exit'].dt.normalize())['net'].sum().reindex(days, fill_value=0.0)
        cd = days[days < corr_hi]
        r = np.corrcoef(sd.reindex(cd), gdd.reindex(cd))[0, 1] if sd.reindex(cd).std() > 0 else np.nan
        sw = sd.reindex(cd).resample('W-FRI').sum(); gw = gdd.reindex(cd).resample('W-FRI').sum()
        rw = np.corrcoef(sw, gw)[0, 1] if sw.std() > 0 else np.nan
        fails = []
        if not mi['pf'] > CRIT['is_pf']: fails.append('IS PF')
        if not mi['sh'] > CRIT['is_sh']: fails.append('IS Sh')
        if not mi['n'] > CRIT['is_n']: fails.append('IS N')
        if not mo['pf'] > CRIT['oos_pf']: fails.append('OOS PF')
        if not mo['sh'] > CRIT['oos_sh']: fails.append('OOS Sh')
        if not abs(r) <= CRIT['corr']: fails.append('corr')
        rows.append({'cfg': cfg, **{f'is_{k}': v for k, v in mi.items()},
                     **{f'oos_{k}': v for k, v in mo.items()},
                     'r_grid_d': r, 'r_grid_w': rw, 'pass': not fails, 'fails': ','.join(fails)})
        t.to_csv(CACHE / f'trades_{cfg}.csv', index=False)
    res = pd.DataFrame(rows)
    res.to_csv(OUT / 'summary.csv', index=False)
    pd.DataFrame(sens).to_csv(OUT / 'spread_sensitivity.csv', index=False)

    # per event type breakdown (A, judge cost), IS+OOS
    ta2 = trades[trades.cfg.str.startswith('A')].copy()
    ta2['net'] = net(ta2, hs, S_EVT_JUDGE)
    bt = ta2.groupby(['cfg', 'type']).agg(n=('net', 'size'), avg=('net', 'mean'),
                                         pf=('net', lambda v: v[v > 0].sum() / max(-v[v < 0].sum(), 1e-9)))
    bt.to_csv(OUT / 'a_by_type.csv')
    print(res.to_string())
    print('grid legs end', gend, 'corr window to', corr_hi)
    print('oanda hour spread pips', hs)


if __name__ == '__main__':
    main()
