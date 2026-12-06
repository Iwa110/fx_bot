import sys
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import study as S

OUT = S.OUT
ep = pd.read_pickle(OUT / 'episodes.pkl')
keys = ['det', 'retr', 'nmax', 'trail']
order = [d[0] for d in S.DETS]

rows = []
for k, g in ep.groupby(keys, sort=False):
    b = g[(g.spread == 2.0) & (g.slip == 0.01)]
    s10 = g[(g.spread == 2.0) & (g.slip == 0.10)]
    e3 = g[(g.spread == 3.0) & (g.slip == 0.01)].R.mean()
    e5 = g[(g.spread == 5.0) & (g.slip == 0.01)].R.mean()
    tru, fal = b[b['class'] == '一致'], b[b['class'] == '誤検知']
    worst = b.R.min()
    worst10 = s10.R.min()
    e_all = b.R.mean()
    row = dict(zip(keys, k))
    row.update({'N': len(b), 'N一致': len(tru), 'N誤': len(fal), 'N約定': int((b.n_tr > 0).sum()),
                'E_all': e_all, 'E_一致': tru.R.mean() if len(tru) else np.nan,
                'WR': (b.R > 0).mean(), 'worst': worst, 'worst_slip10': worst10,
                '誤検知ΣR': fal.R.sum(), 'E_spr3': e3, 'E_spr5': e5, 'ΣR': b.R.sum()})
    row['合格'] = bool(e_all > 0.5 and e_all > 0 and worst10 >= -1.2)
    row['合格(一致>0.5,全>0)'] = bool((row['E_一致'] > 0.5) and e_all > 0 and worst10 >= -1.2)
    rows.append(row)
T = pd.DataFrame(rows)
T['det'] = pd.Categorical(T['det'], order, ordered=True)
T = T.sort_values(keys).reset_index(drop=True)
T.to_csv(OUT / 'summary.csv', index=False)
pd.set_option('display.width', 250)
print(T.round(2).to_string())
print('pass literal', T['合格'].sum(), 'pass alt', T['合格(一致>0.5,全>0)'].sum())

# ---- detections table (a)
allk = []
for name in order:
    d = pd.read_csv(OUT / f'det_{name}.csv', parse_dates=['t_detect'])
    d.insert(0, 'det', name)
    allk.append(d)
D = pd.concat(allk)
D['JST'] = D['t_detect'] + pd.Timedelta(hours=9)
D[['det', 't_detect', 'JST', 'H', 'L', 'drop', 'thr', 'class', 'cluster']].to_csv(OUT / 'detections.csv', index=False)
print('\nknown clusters caught per det:')
for name in order:
    dd = D[D.det == name]
    caught = set(dd.cluster[dd.cluster != ''])
    miss = ['/'.join(c) for c in S.CLUSTERS if '/'.join(c) not in caught]
    print(name, f'{len(caught)}/7', 'missed:', miss)

# ---- (c) correlation with Grid / MR_AC
lf = pd.read_pickle(S.CACHE / 'grid_v8_legs.pkl')
lf['exit'] = pd.to_datetime(lf['exit'], utc=True).dt.tz_localize(None)
grid = lf.groupby(lf['exit'].dt.normalize())['pnl'].sum()
mr = pd.read_csv(S.ROOT / 'optimizer' / 'mr_joint_basket_mc_merged_trades.csv')
mr = mr[mr.pair == 'AUDCAD']
mr['exit_t'] = pd.to_datetime(mr['exit_t'], utc=True).dt.tz_localize(None)
mrd = mr.groupby(mr['exit_t'].dt.normalize())['net_jpy'].sum()

print('\n(c) correlation (base retr0.5 n2 trail1.0 spread2.0)')
crow = []
for name in order:
    b = ep[(ep.det == name) & (ep.retr == 0.5) & (ep.nmax == 2) & (ep.trail == 1.0) & (ep.spread == 2.0) & (ep.slip == 0.01)]
    tr = [t for ts in b.trades for t in ts]
    sd = pd.Series([t['R'] for t in tr], index=pd.DatetimeIndex([t['exit_t'] for t in tr]).normalize())
    sd = sd.groupby(level=0).sum()
    act = set()
    for t in tr:
        act |= set(pd.bdate_range(t['entry_t'].normalize(), t['exit_t'].normalize()))
    out = {'det': name}
    for lab, ser, end in (('Grid', grid, grid.index.max()), ('MR_AC', mrd, mrd.index.max())):
        days = pd.bdate_range('2015-12-28', end)
        a, c = sd.reindex(days, fill_value=0), ser.reindex(days, fill_value=0)
        out[f'r_{lab}_d'] = np.corrcoef(a, c)[0, 1]
        am, cm = a.resample('ME').sum(), c.resample('ME').sum()
        out[f'r_{lab}_m'] = np.corrcoef(am, cm)[0, 1]
        actd = [x for x in days if x in act]
        out[f'{lab}_active_days'] = len(actd)
        out[f'{lab}_mean_active'] = c.reindex(actd).mean()
        out[f'{lab}_mean_all'] = c.mean()
    crow.append(out)
C = pd.DataFrame(crow)
C.to_csv(OUT / 'corr.csv', index=False)
print(C.round(3).to_string())
