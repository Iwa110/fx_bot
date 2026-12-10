from base import *
import eng, mc as MCM
from synth import load1h
rows=[]
# N2: daily-timeframe tiered MR on the 4 real crosses
for p,cost in [('AUDCAD',2.0),('CADCHF',2.5),('AUDNZD',2.5),('EURGBP',2.0)]:
    d=load1h(p).resample('1D').agg({'open':'first','high':'max','low':'min','close':'last'}).dropna()
    d=d[d.index.dayofweek<5]
    for n_ in [20,30]:
        ind=M.add_indicators(d.copy(),n_,14,250,5,7)
        for mh in [10,20]:
            _,tr=eng.run(ind,1e-4,cost,T.make_cfg(n=n_,max_hold=mh,vol_throttle_th=0.8))
            print('D1',p,n_,mh,fmt(summarize(tr)))
# N3: weekend gap fade on 1h crosses: if Monday open gaps from Friday close by > k*ATR(1h,24), fade toward Fri close; exit at fill or after H hours
def gapfade(p,cost,k,H):
    d=load1h(p); d['atr']=(d.high-d.low).rolling(24).mean().shift(1)
    gaps=[]
    t=d.index; prev=None
    for i in range(1,len(d)):
        if (t[i]-t[i-1])>pd.Timedelta(hours=24):
            fc=d.close.iloc[i-1]; mo=d.open.iloc[i]; a=d.atr.iloc[i]
            if np.isnan(a) or a<=0: continue
            g=mo-fc
            if abs(g)<k*a: continue
            side=-np.sign(g); seg=d.iloc[i:i+H]
            hit = (seg.low<=fc).any() if side<0 else (seg.high>=fc).any()
            ex = fc if hit else seg.close.iloc[-1]
            pnl=(ex-mo)*side/1e-4-cost
            gaps.append({'entry_t':t[i],'exit_t':t[i],'net_pips':pnl,'reason':'x','lot':1})
    return gaps
for p,cost in [('AUDCAD',2.0),('CADCHF',2.5),('AUDNZD',2.5),('EURGBP',2.0)]:
    for k in [0.5,1.0,2.0]:
        for H in [4,24]:
            tr=gapfade(p,cost,k,H)
            if len(tr)<20: print('GAP',p,k,H,'n',len(tr)); continue
            print('GAP',p,k,H,fmt(summarize(tr)))
