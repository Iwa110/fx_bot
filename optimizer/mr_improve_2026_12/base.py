import sys, os
sys.path.insert(0, os.path.join(os.environ.get('FX_BOT_DIR', '.'), 'optimizer'))
import numpy as np, pandas as pd
import dynamic_lot_mr_bt as M
import mr_tiered_transfer_bt as T
IS_END = pd.Timestamp('2022-01-01', tz='UTC')
def seg_stats(trades, lo=None, hi=None):
    tr=[t for t in trades if (lo is None or t['entry_t']>=lo) and (hi is None or t['entry_t']<hi)]
    return M._metrics(tr)
def summarize(trades):
    out={}
    out['full']=M._metrics(trades)
    out['IS']=seg_stats(trades,None,IS_END)
    out['OOS']=seg_stats(trades,IS_END,None)
    out['wfo']={y:seg_stats(trades,pd.Timestamp(f'{y}-01-01',tz='UTC'),pd.Timestamp(f'{y+1}-01-01',tz='UTC'))['pf'] for y in range(2016,2027)}
    return out
def fmt(s):
    f=lambda m:f"n{m['n']} PF{m['pf']:.2f} net{m['net_pips']:.0f} dd{m['max_dd_pips']:.0f}"
    w=' '.join(f"{y%100}:{v:.2f}" for y,v in s['wfo'].items())
    oos_w=[v for y,v in s['wfo'].items() if y>=2022]
    return f"IS[{f(s['IS'])}] OOS[{f(s['OOS'])}] wfoMinOOS{min(oos_w):.2f} | {w}"
