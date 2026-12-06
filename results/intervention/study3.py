"""Run 3 (2026-12-06): exits only. Reuses study.py (data / detection) and run2 conventions.

Fixed : 2.0 yen detection, 50% retrace sell limit, max 2 entries (0.5R each), SL (b) = running low
        + 78.6% x (H - low) + 0.20 fixed per entry, calendar (i) +-30 min, spread 2.0 (+5.0),
        slippage 10 pips on stop fills (incl. breakeven stops).
Exits : E1 [base, = run2]: half at detection-bar low (only if below entry), rest time exit 7 bd
        X1: half at +1.0R (per entry), then SL to breakeven, time exit 7 bd
        X2: at +0.5R move SL to breakeven; TP all at detection low - 0.5 x drop (only if below
            entry); else time exit 7 bd
Rule  : stop is checked before TP inside a bar; a breakeven move takes effect from the next bar.
        Breakeven = buy-back at the entry price (ask), i.e. bid trigger entry - spread.
Verification B (2010-2012 reversed, OOS) not run: no local USDJPY data before 2014-12.
Run   : ../../.venv_dukas/bin/python -I study3.py   (from results/intervention/)
Out   : run3/
"""
import sys
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import study as S

OUT = HERE / 'run3'
OUT.mkdir(exist_ok=True)
SLIP, NMAX, RETR, HOLD = 0.10, 2, 0.5, 7


def bday_end(t, n):
    return pd.Timestamp(np.busday_offset(t.date(), n, roll='forward')) + (t - t.normalize())


def sim(m, e, exit_mode, spread):
    t0, H, Ldet = e['t_detect'], e['H'], e['L']
    drop = H - Ldet
    win_end = pd.Timestamp(np.busday_offset(t0.date(), 10, roll='forward')) + pd.Timedelta(days=1)
    p = m.loc[t0:win_end + pd.Timedelta(days=30)]
    o, h, l, c = (p[x].to_numpy() for x in ('open', 'high', 'low', 'close'))
    idx = p.index
    runL, trades, pos, armed = Ldet, [], None, True

    def leg(frac, px_bid, slip):
        return frac * (pos['entry'] - (px_bid + spread + slip)) / pos['risk'] / NMAX

    def done(t):
        mfe = (pos['entry'] - pos['minlow']) / pos['risk'] / NMAX if np.isfinite(pos['minlow']) else 0.0
        trades.append({'entry_t': pos['entry_t'], 'exit_t': t, 'entry': pos['entry'], 'sl0': pos['sl0'],
                       'R': pos['R'], 'mfe_R': mfe, 'exits': '+'.join(pos['exits'])})

    for j in range(len(p)):
        t = idx[j]
        if pos is None:
            if len(trades) >= NMAX or t >= win_end:
                break
            lvl = runL + RETR * (H - runL)
            if armed and h[j] >= lvl:
                px = max(o[j], lvl)
                sl = runL + 0.786 * (H - runL) + 0.20
                risk = sl - px + spread
                if exit_mode == 'E1':
                    tp, tp_frac = (Ldet if Ldet < px - spread else None), 0.5
                elif exit_mode == 'X1':
                    tp, tp_frac = px - spread - 1.0 * risk, 0.5       # bid level where pnl = +1R
                else:
                    tgt = Ldet - 0.5 * drop
                    tp, tp_frac = (tgt if tgt < px - spread else None), 1.0
                pos = {'entry_t': t, 'entry': px, 'sl0': sl, 'sl': sl, 'risk': risk, 'tp': tp,
                       'tp_frac': tp_frac, 'open': 1.0, 'R': 0.0, 'minlow': np.inf,
                       'be_trig': px - spread - 0.5 * risk if exit_mode == 'X2' else None,
                       'be_next': False, 't_end': bday_end(t, HOLD), 'exits': []}
                if h[j] >= sl:                                   # same-bar stop (conservative)
                    pos['R'] += leg(1.0, sl, SLIP); pos['exits'].append('SL'); pos['minlow'] = px
                    done(t); pos, armed = None, False
                runL = min(runL, l[j])
                continue
            runL = min(runL, l[j])
            if not armed and c[j] < runL + RETR * (H - runL):
                armed = True
            continue
        # ---- in position
        if pos['be_next']:
            pos['sl'] = min(pos['sl'], pos['entry'] - spread)
            pos['be_next'] = False
        if h[j] >= pos['sl']:
            tag = 'BE' if pos['sl'] < pos['sl0'] else 'SL'
            pos['R'] += leg(pos['open'], max(o[j], pos['sl']), SLIP); pos['exits'].append(tag)
            pos['minlow'] = min(pos['minlow'], l[j])
            done(t); pos, armed = None, False
            runL = min(runL, l[j])
            continue
        if pos['tp'] is not None and l[j] <= pos['tp']:
            frac = pos['tp_frac'] if pos['tp_frac'] < 1 else pos['open']
            pos['R'] += leg(frac, min(o[j], pos['tp']), 0.0); pos['exits'].append('TP')
            pos['open'] -= frac
            pos['tp'] = None
            if exit_mode == 'X1':
                pos['be_next'] = True
            if pos['open'] <= 1e-9:
                pos['minlow'] = min(pos['minlow'], l[j])
                done(t); pos, armed = None, False
                runL = min(runL, l[j])
                continue
        if pos['be_trig'] is not None and l[j] <= pos['be_trig']:
            pos['be_next'], pos['be_trig'] = True, None
        if t >= pos['t_end']:
            pos['R'] += leg(pos['open'], o[j], 0.0); pos['exits'].append('TIME')
            pos['minlow'] = min(pos['minlow'], l[j])
            done(t); pos, armed = None, False
            continue
        pos['minlow'] = min(pos['minlow'], l[j])
        runL = min(runL, l[j])
    if pos is not None:
        pos['R'] += leg(pos['open'], c[-1], 0.0); pos['exits'].append('END')
        done(idx[-1])
    return trades


def summarize(ep):
    rows = []
    for ex, g in ep.groupby('exit', sort=False):
        b, b5 = g[g.spread == 2.0], g[g.spread == 5.0]
        tru, fal = b[b['class'] == '一致'], b[b['class'] == '誤検知']
        r = {'exit': ex, 'N': len(b), 'N一致': len(tru), 'N誤': len(fal),
             'E_一致': tru.R.mean(), 'E_all': b.R.mean(), 'E_LOO': b.drop(b.R.idxmax()).R.mean(),
             'WR': (b.R > 0).mean(), 'worst': b.R.min(), '誤検知ΣR': fal.R.sum(),
             'E_一致_spr5': b5[b5['class'] == '一致'].R.mean(), 'E_all_spr5': b5.R.mean(),
             'LOO_spr5': b5.drop(b5.R.idxmax()).R.mean()}
        r['A合格'] = bool(r['E_一致'] > 0.5 and r['E_LOO'] > 0)
        rows.append(r)
    return pd.DataFrame(rows)


def main():
    m = S.load_dukas()
    d = S.daily(m)
    a1 = S.h1atr(m)
    ev, blk = S.load_calendar()
    det, _ = S.detect(m, d, a1, ev, blk, 'yen', 2.0, cal_mode='pm30')
    det = S.classify(det)
    det.to_csv(OUT / 'A_detections.csv', index=False)
    rows = []
    for ex in ('E1', 'X1', 'X2'):
        for spr in (2.0, 5.0):
            for _, e in det.iterrows():
                tr = sim(m, e, ex, spr / 100)
                rows.append({'exit': ex, 'spread': spr, 't_detect': e['t_detect'], 'class': e['class'],
                             'cluster': e['cluster'], 'n_tr': len(tr), 'R': sum(x['R'] for x in tr),
                             'MFE_R': sum(x['mfe_R'] for x in tr),
                             'trades': ' | '.join(f"{x['entry_t']:%m-%d %H:%M} @{x['entry']:.2f} "
                                                  f"SL{x['sl0']:.2f} {x['exits']} {x['R']:+.2f}R" for x in tr)})
    ep = pd.DataFrame(rows)
    ep.to_csv(OUT / 'A_episodes.csv', index=False)
    T = summarize(ep)
    T.to_csv(OUT / 'A_summary.csv', index=False)
    pd.set_option('display.width', 250)
    print(T.round(2).to_string())
    print(ep[ep.spread == 2.0].drop(columns=['spread', 'cluster']).round(2).to_string())


if __name__ == '__main__':
    main()
