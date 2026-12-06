"""Run 2 (2026-12-06): exits and SL only. Reuses study.py (run 1) data / detection.

Fixed : detection 2.0 yen drop within 60 min & window high within 1% of 60-day high,
        entry = sell limit at 50% retrace of (H - running low), max 2 entries/episode,
        1R per episode split evenly (each entry 0.5R at its SL), spread 2.0 pips (+5.0),
        slippage 10 pips on stop fills.
Vars  : calendar (i) pm30 = drop window [t_high, t_detect] within +-30 min of a release [run 1]
                 (ii) post15 = detection time 0..15 min after a release
        SL    (a) detection-day high + 0.30 [run 1]  (b) running low + 78.6% x (H - low) + 0.20,
              fixed at each entry
        exit  E1 half at the detection-bar low (limit), rest time exit 7 business days
              E2 all time exit 7 business days
              E3 trail ATR(D1) x1.5 + time exit 15 business days [run 1, comparison]
Run   : ../../.venv_dukas/bin/python -I study2.py   (from results/intervention/)
Out   : run2_2026-12-06/
"""
import sys
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import study as S

OUT = HERE / 'run2_2026-12-06'
OUT.mkdir(exist_ok=True)
SLIP = 0.10
NMAX = 2
RETR = 0.5


def bday_end(t, n):
    """Same clock time n business days after t."""
    return pd.Timestamp(np.busday_offset(t.date(), n, roll='forward')) + (t - t.normalize())


def sim(m, d, e, sl_mode, exit_mode, spread):
    t0 = e['t_detect']
    H, Ldet = e['H'], e['L']
    sl_day = max(e['day_high'], H) + 0.30
    win_end = pd.Timestamp(np.busday_offset(t0.date(), 10, roll='forward')) + pd.Timedelta(days=1)
    p = m.loc[t0:win_end + pd.Timedelta(days=30)]
    o, h, l, c = (p[x].to_numpy() for x in ('open', 'high', 'low', 'close'))
    idx = p.index
    runL = Ldet
    trades, pos, armed = [], None, True

    def close_leg(frac, t, px_bid, reason):
        slip = SLIP if reason == 'SL' else 0.0
        pnl = pos['entry'] - (px_bid + spread + slip)
        return frac * pnl / pos['risk'] / NMAX

    for j in range(len(p)):
        t = idx[j]
        if pos is None:
            if len(trades) >= NMAX or t >= win_end:
                break
            lvl = runL + RETR * (H - runL)
            if armed and h[j] >= lvl:
                px = max(o[j], lvl)
                sl = sl_day if sl_mode == 'a' else runL + 0.786 * (H - runL) + 0.20
                hold = 15 if exit_mode == 'E3' else 7
                tp = Ldet if (exit_mode == 'E1' and Ldet < px - spread) else None
                pos = {'entry_t': t, 'entry': px, 'sl': sl, 'risk': sl - px + spread, 'tp': tp,
                       'open': 1.0, 'R': 0.0, 'minlow': np.inf, 'maxhigh': h[j],
                       'atrd': d['atr'].asof(t.normalize()), 't_end': bday_end(t, hold), 'exits': []}
                if h[j] >= sl:                         # same-bar stop (conservative)
                    pos['R'] += close_leg(1.0, t, sl, 'SL'); pos['exits'].append('SL')
                    pos['minlow'] = px
                    trades.append(finish(pos, t)); pos, armed = None, False
                runL = min(runL, l[j])
                continue
            runL = min(runL, l[j])
            if not armed and c[j] < runL + RETR * (H - runL):
                armed = True
            continue
        # ---- in position: stop first (conservative), then TP, then time
        stop = pos['sl']
        if exit_mode == 'E3' and np.isfinite(pos['minlow']):
            stop = min(stop, pos['minlow'] + 1.5 * pos['atrd'])
        pos['maxhigh'] = max(pos['maxhigh'], h[j])
        if h[j] >= stop:
            why = 'SL' if stop >= pos['sl'] - 1e-9 else 'TRAIL'
            pos['R'] += close_leg(pos['open'], t, max(o[j], stop), 'SL')
            pos['exits'].append(why)
            pos['minlow'] = min(pos['minlow'], l[j])
            trades.append(finish(pos, t)); pos, armed = None, False
            runL = min(runL, l[j])
            continue
        if pos['tp'] is not None and l[j] <= pos['tp']:
            pos['R'] += close_leg(0.5, t, min(o[j], pos['tp']), 'TP')
            pos['open'] = 0.5
            pos['exits'].append('TP')
            pos['tp'] = None
        if t >= pos['t_end']:
            pos['R'] += close_leg(pos['open'], t, o[j], 'TIME')
            pos['exits'].append('TIME')
            pos['minlow'] = min(pos['minlow'], l[j])
            trades.append(finish(pos, t)); pos, armed = None, False
            continue
        pos['minlow'] = min(pos['minlow'], l[j])
        runL = min(runL, l[j])
    if pos is not None:
        pos['R'] += close_leg(pos['open'], idx[-1], c[-1], 'END'); pos['exits'].append('END')
        trades.append(finish(pos, idx[-1]))
    return trades


def finish(pos, t):
    mfe = (pos['entry'] - pos['minlow']) / pos['risk'] / NMAX if np.isfinite(pos['minlow']) else 0.0
    mae = (pos['maxhigh'] - pos['entry']) / pos['risk'] / NMAX
    return {'entry_t': pos['entry_t'], 'exit_t': t, 'entry': pos['entry'], 'sl': pos['sl'],
            'risk_yen': pos['risk'], 'R': pos['R'], 'mfe_R': mfe, 'mae_R': mae,
            'exits': '+'.join(pos['exits'])}


def main():
    m = S.load_dukas()
    d = S.daily(m)
    a1 = S.h1atr(m)
    ev, blk = S.load_calendar()
    rows = []
    for cal in ('pm30', 'post15'):
        det, _ = S.detect(m, d, a1, ev, blk, 'yen', 2.0, cal_mode=cal)
        det = S.classify(det)
        det.to_csv(OUT / f'det_{cal}.csv', index=False)
        for slm in ('a', 'b'):
            for ex in ('E1', 'E2', 'E3'):
                for spr in (2.0, 5.0):
                    for _, e in det.iterrows():
                        tr = sim(m, d, e, slm, ex, spr / 100)
                        rows.append({'cal': cal, 'sl': slm, 'exit': ex, 'spread': spr,
                                     't_detect': e['t_detect'], 'class': e['class'],
                                     'cluster': e['cluster'], 'n_tr': len(tr),
                                     'R': sum(x['R'] for x in tr),
                                     'MFE_R': sum(x['mfe_R'] for x in tr),
                                     'MAE_R': max([x['mae_R'] for x in tr], default=0.0),
                                     'trades': ' | '.join(
                                         f"{x['entry_t']:%m-%d %H:%M} @{x['entry']:.2f} SL{x['sl']:.2f} "
                                         f"{x['exits']} {x['R']:+.2f}R" for x in tr)})
    ep = pd.DataFrame(rows)
    ep.to_csv(OUT / 'episodes.csv', index=False)

    summ = []
    for (cal, slm, ex), g in ep.groupby(['cal', 'sl', 'exit'], sort=False):
        b = g[g.spread == 2.0]
        b5 = g[g.spread == 5.0]
        tru, fal = b[b['class'] == '一致'], b[b['class'] == '誤検知']
        loo = b.drop(b.R.idxmax()).R.mean()
        r = {'cal': cal, 'sl': slm, 'exit': ex, 'N': len(b), 'N一致': len(tru), 'N誤': len(fal),
             'E_all': b.R.mean(), 'E_一致': tru.R.mean(), 'E_LOO': loo, 'WR': (b.R > 0).mean(),
             'worst': b.R.min(), '誤検知ΣR': fal.R.sum(), 'E_spr5': b5.R.mean(),
             'LOO_spr5': b5.drop(b5.R.idxmax()).R.mean(), 'worst_spr5': b5.R.min()}
        # 判定: E[R](一致局面)>0.5, LOO>0, 誤検知込みE>0, 最悪>=-1.2 (spread 2.0, slip 10pips)
        r['合格'] = bool(r['E_一致'] > 0.5 and loo > 0 and r['E_all'] > 0 and r['worst'] >= -1.2)
        r['合格(E_all>0.5)'] = bool(r['E_all'] > 0.5 and loo > 0 and r['worst'] >= -1.2)
        summ.append(r)
    T = pd.DataFrame(summ)
    T.to_csv(OUT / 'summary.csv', index=False)
    pd.set_option('display.width', 250)
    print(T.round(2).to_string())
    print(ep[ep.spread == 2.0].drop(columns=['trades', 'spread']).round(2).to_string())


if __name__ == '__main__':
    main()
