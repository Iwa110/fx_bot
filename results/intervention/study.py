"""USDJPY intervention-fade event study (verification only, not a repo script).

Prices: Dukascopy BID 5m 2015-07..2026-06-30 + Dukascopy 1m (resampled) to 2026-12-01.
Cross-check: MT5 OANDA M5 (server = NY+7) 2025-08-04..2026-12-04.
"""
import sys
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path('/Users/iwa/fx_bot_sync/fx_bot')
DATA = ROOT / 'data'
HERE = Path(__file__).parent
OUT = HERE / 'run1_2026-12-06'
CACHE = HERE / 'cache'
CACHE.mkdir(exist_ok=True)
CAL_FROZEN = HERE / 'calendar_used.csv'
NY = 'America/New_York'

KNOWN = ['2022-09-22', '2022-10-21', '2022-10-24', '2024-04-29', '2024-05-01', '2024-07-11',
         '2024-07-12', '2026-01-23', '2026-04-30', '2026-05-04', '2026-05-06', '2026-07-30',
         '2026-07-31', '2026-08-03']
CLUSTERS = [['2022-09-22'], ['2022-10-21', '2022-10-24'], ['2024-04-29', '2024-05-01'],
            ['2024-07-11', '2024-07-12'], ['2026-01-23'], ['2026-04-30', '2026-05-04', '2026-05-06'],
            ['2026-07-30', '2026-07-31', '2026-08-03']]


# ------------------------------------------------------------------ data
def load_dukas():
    f = CACHE / 'usdjpy_5m.pkl'
    if f.exists():
        return pd.read_pickle(f)
    a = pd.read_csv(DATA / 'USDJPY_5m_dukas.csv', parse_dates=['datetime']).set_index('datetime')
    a = a.loc[:'2026-06-29 23:55', ['open', 'high', 'low', 'close']]
    b = pd.concat([pd.read_csv(DATA / x, parse_dates=['datetime'])
                   for x in ('USDJPY_1m_dukas.csv', 'USDJPY_1m_dukas_ext.csv')])
    b = b.drop_duplicates('datetime').set_index('datetime').sort_index().loc['2026-06-30':]
    b = b.resample('5min', label='left', closed='left').agg(
        {'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last'}).dropna()
    m = pd.concat([a, b]).sort_index()
    m = m[~m.index.duplicated()]
    m.to_pickle(f)
    return m


def load_oanda():
    o = pd.read_csv(DATA / 'USDJPY_M5_oanda.csv', parse_dates=['time']).set_index('time')
    loc = (o.index - pd.Timedelta(hours=7)).tz_localize(NY, ambiguous='NaT', nonexistent='NaT')
    o.index = loc.tz_convert('UTC').tz_localize(None)
    return o[o.index.notna()][['open', 'high', 'low', 'close']]


# ------------------------------------------------------------------ calendar
def load_calendar(bars=None):
    if CAL_FROZEN.exists():
        c = pd.read_csv(CAL_FROZEN, parse_dates=['start', 'end'])
        ev = np.array(sorted(c.loc[c.kind == 'event', 'start']), dtype='datetime64[ns]')
        blk = list(zip(c.loc[c.kind == 'window', 'start'], c.loc[c.kind == 'window', 'end']))
        return ev, blk
    ev, blk = _build_calendar()
    rows = [('event', pd.Timestamp(e), pd.Timestamp(e)) for e in ev] + [('window', s, e) for s, e in blk]
    pd.DataFrame(rows, columns=['kind', 'start', 'end']).to_csv(CAL_FROZEN, index=False)
    return ev, blk


def _build_calendar():
    ff = pd.read_csv(ROOT / 'optimizer' / 'econ_calendar' / 'ff_calendar_utc.csv',
                     parse_dates=['datetime_utc'])
    ff = ff[ff.currency.isin(['USD', 'JPY']) & ((ff.impact == 'high') | (ff.cb == 1))]
    ev = list(ff.datetime_utc)
    off = pd.read_csv(ROOT / 'backtests' / 'usdjpy_event_2026_12' / 'events_official_2025_2026.csv')
    off = off[off.date > '2025-04-07']
    blk = []                                   # (start, end) blackout windows for untimed BOJ
    for typ, d in zip(off.type, off.date):
        if typ in ('CPI', 'NFP'):
            ev.append(pd.Timestamp(f'{d} 08:30').tz_localize(NY).tz_convert('UTC').tz_localize(None))
        elif typ == 'FOMC':
            ev.append(pd.Timestamp(f'{d} 14:00').tz_localize(NY).tz_convert('UTC').tz_localize(None))
        else:  # BOJ: release time not fixed (approx 02:30-04:30 UTC) -> 02:00-05:00 UTC window
            blk.append((pd.Timestamp(f'{d} 02:00'), pd.Timestamp(f'{d} 05:00')))
    ev = np.array(sorted(ev), dtype='datetime64[ns]')
    return ev, blk


def post_event(ev, blk, t, post=pd.Timedelta(minutes=15)):
    """(ii): True if detection time t is 0..15 min after a release (untimed BOJ window: start..end+15)."""
    a, b = np.datetime64(t - post), np.datetime64(t)
    i = np.searchsorted(ev, a)
    if i < len(ev) and ev[i] <= b:
        return True
    return any(s <= t <= e + post for s, e in blk)


def near_event(ev, blk, t0, t1, pad=pd.Timedelta(minutes=30)):
    """True if an event is in [t0-pad, t1+pad]."""
    a, b = np.datetime64(t0 - pad), np.datetime64(t1 + pad)
    i = np.searchsorted(ev, a)
    if i < len(ev) and ev[i] <= b:
        return True
    for s, e in blk:
        if s - pad <= t1 and e + pad >= t0:
            return True
    return False


# ------------------------------------------------------------------ indicators
def daily(m):
    d = m.resample('1D').agg({'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last'}).dropna()
    d = d[m['close'].resample('1D').count().reindex(d.index) >= 100]
    pc = d['close'].shift(1)
    tr = pd.concat([d.high - d.low, (d.high - pc).abs(), (d.low - pc).abs()], axis=1).max(axis=1)
    d['atr'] = tr.rolling(14).mean().shift(1)          # known at the start of the day
    d['hi60'] = d['high'].rolling(60).max().shift(1)    # prior 60 trading days
    return d


def h1atr(m):
    h = m.resample('1h').agg({'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last'}).dropna()
    pc = h['close'].shift(1)
    tr = pd.concat([h.high - h.low, (h.high - pc).abs(), (h.low - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(14).mean().shift(1)               # completed hours only


# ------------------------------------------------------------------ detection
def detect(m, d, atr1h, ev, blk, mode, val, lock_bd=10, start='2015-10-01', cal_mode='pm30'):
    m = m.loc[start:]
    hi, lo = m['high'].to_numpy(), m['low'].to_numpy()
    idx = m.index
    day = idx.normalize()
    # running intraday high (UTC day) up to and incl. bar
    dhi = m['high'].groupby(day).cummax().to_numpy()
    hi60 = d['hi60'].reindex(pd.DatetimeIndex(day.unique())).ffill().reindex(day).to_numpy()
    a1 = atr1h.reindex(idx.floor('1h')).ffill().to_numpy()
    W = 12
    from numpy.lib.stride_tricks import sliding_window_view
    win = sliding_window_view(np.concatenate([np.full(W - 1, np.nan), hi]), W)
    arg = np.nanargmax(np.where(np.isnan(win), -np.inf, win), axis=1)
    H = win[np.arange(len(win)), arg]
    drop = H - lo
    thr = np.full(len(m), val) if mode == 'yen' else val * a1
    ref = np.fmax(hi60, dhi)
    cand = (arg < W - 1) & (drop >= thr) & (H >= 0.99 * ref)
    out, lock_until = [], None
    rej = []
    for i in np.flatnonzero(cand):
        t = idx[i]
        if lock_until is not None and t < lock_until:
            continue
        tH = idx[i - (W - 1 - arg[i])]
        bad = (near_event(ev, blk, tH, t + pd.Timedelta(minutes=5)) if cal_mode == 'pm30'
               else post_event(ev, blk, t + pd.Timedelta(minutes=5)))
        if bad:
            rej.append(t)
            continue
        out.append({'t_bar': t, 't_detect': t + pd.Timedelta(minutes=5), 't_high': tH,
                    'H': H[i], 'L': lo[i], 'drop': drop[i], 'thr': thr[i],
                    'day_high': dhi[i], 'hi60': hi60[i]})
        lock_until = pd.Timestamp(np.busday_offset(t.date(), lock_bd, roll='forward')) + pd.Timedelta(days=1)
    return pd.DataFrame(out), rej


def classify(det):
    lab, clu = [], []
    for t in det['t_detect']:
        dates = {t.date(), (t + pd.Timedelta(hours=9)).date()}   # UTC / JST date
        hit = None
        for k, c in enumerate(CLUSTERS):
            cd = [pd.Timestamp(x).date() for x in c]
            if any(abs((x - y).days) <= 1 for x in dates for y in cd):
                hit = k
        lab.append('一致' if hit is not None else '誤検知')
        clu.append('/'.join(CLUSTERS[hit]) if hit is not None else '')
    det = det.copy()
    det['class'] = lab
    det['cluster'] = clu
    return det


# ------------------------------------------------------------------ episode sim
def sim_episode(m, d, e, retr, nmax, trail_k, spread, slip, entry_bd=10, hold_bd=15):
    """Sell-limit re-entries at retr retrace of (H - running low). Risk per episode = 1R split
    evenly over nmax entries (each entry 1/nmax R at the fixed SL). Returns list of trades."""
    sl0 = max(e['day_high'], e['H']) + 0.30
    t0 = e['t_detect']
    win_end = pd.Timestamp(np.busday_offset(t0.date(), entry_bd, roll='forward')) + pd.Timedelta(days=1)
    horizon = win_end + pd.Timedelta(days=30)
    p = m.loc[t0:horizon]
    o, h, l, c = (p[x].to_numpy() for x in ('open', 'high', 'low', 'close'))
    idx = p.index
    H = e['H']
    runL = e['L']
    trades, pos, armed = [], None, True
    for j in range(len(p)):
        t = idx[j]
        if pos is None:
            if len(trades) >= nmax or t >= win_end:
                if t >= win_end:
                    break
                break
            lvl = runL + retr * (H - runL)
            if armed and h[j] >= lvl:
                px = max(o[j], lvl)
                atrd = d['atr'].asof(t.normalize())
                pos = {'entry_t': t, 'entry': px, 'minlow': np.inf, 'atrd': atrd,
                       't_end': pd.Timestamp(np.busday_offset(t.date(), hold_bd, roll='forward'))
                       + pd.Timedelta(hours=t.hour, minutes=t.minute)}
                # same-bar stop check (conservative)
                if h[j] >= sl0:
                    trades.append(close(pos, t, max(o[j], sl0) if o[j] > px else sl0, 'SL', sl0, spread, slip, nmax))
                    pos, armed = None, False
                runL = min(runL, l[j])
                continue
            runL = min(runL, l[j])
            if not armed and c[j] < runL + retr * (H - runL):
                armed = True
            continue
        # in position
        sl = min(sl0, pos['minlow'] + trail_k * pos['atrd'])
        if h[j] >= sl:
            reason = 'SL' if sl >= sl0 - 1e-9 else 'TRAIL'
            trades.append(close(pos, t, max(o[j], sl), reason, sl0, spread, slip, nmax))
            pos, armed = None, False
            runL = min(runL, l[j])
            continue
        if t >= pos['t_end']:
            trades.append(close(pos, t, o[j], 'TIME', sl0, spread, 0.0, nmax))
            pos, armed = None, False
            continue
        pos['minlow'] = min(pos['minlow'], l[j])
        runL = min(runL, l[j])
    if pos is not None:   # data end
        trades.append(close(pos, idx[-1], c[-1], 'END', sl0, spread, 0.0, nmax))
    return trades


def close(pos, t, px_bid, reason, sl0, spread, slip, nmax):
    entry = pos['entry']
    exit_ask = px_bid + spread + (slip if reason in ('SL', 'TRAIL') else 0.0)
    risk = (sl0 - entry) + spread                  # loss per unit at fixed SL (ex-slip)
    pnl = entry - exit_ask
    return {'entry_t': pos['entry_t'], 'exit_t': t, 'entry': entry, 'exit': exit_ask,
            'reason': reason, 'risk_yen': risk, 'R': pnl / risk / nmax}


# ------------------------------------------------------------------ main
DETS = [('1.5円', 'yen', 1.5), ('2.0円', 'yen', 2.0), ('2.5円', 'yen', 2.5),
        ('ATR1h×4', 'atr', 4.0), ('ATR1h×6', 'atr', 6.0)]


def run(m, tag):
    d = daily(m)
    a1 = h1atr(m)
    ev, blk = load_calendar(m)
    dets = {}
    for name, mode, val in DETS:
        det, rej = detect(m, d, a1, ev, blk, mode, val, start='2015-10-01' if tag == 'dukas' else '2025-11-01')
        det = classify(det) if len(det) else det
        dets[name] = (det, rej)
    return d, dets


def main():
    m = load_dukas()
    print('dukas', m.index.min(), m.index.max(), len(m))
    d, dets = run(m, 'dukas')
    rows, epi_all = [], []
    for name, (det, rej) in dets.items():
        det.to_csv(OUT / f'det_{name}.csv', index=False)
        print(name, 'det', len(det), 'rej_by_cal', len(rej))
        for retr in (0.382, 0.5):
            for nmax in (2, 3):
                for k in (1.0, 1.5):
                    for spr in (2.0, 3.0, 5.0):
                        for slip in (0.01, 0.10):
                            for _, e in det.iterrows():
                                tr = sim_episode(m, d, e, retr, nmax, k, spr / 100, slip)
                                R = sum(x['R'] for x in tr)
                                epi_all.append({'det': name, 'retr': retr, 'nmax': nmax, 'trail': k,
                                                'spread': spr, 'slip': slip, 't_detect': e['t_detect'],
                                                'class': e['class'], 'n_tr': len(tr), 'R': R,
                                                'exits': ','.join(x['reason'] for x in tr),
                                                'trades': tr})
    ep = pd.DataFrame(epi_all)
    ep.drop(columns='trades').to_csv(OUT / 'episodes.csv', index=False)
    ep.to_pickle(OUT / 'episodes.pkl')


if __name__ == '__main__':
    main()
