from base import *
from synth import load1h
def gapfade(p,cost,k,H,delay):
    d=load1h(p); d['atr']=(d.high-d.low).rolling(24).mean().shift(1); t=d.index; out=[]; gs=[]
    for i in range(1,len(d)-H-delay):
        if (t[i]-t[i-1])>pd.Timedelta(hours=24):
            fc=d.close.iloc[i-1]; a=d.atr.iloc[i]; g=d.open.iloc[i]-fc
            if np.isnan(a) or abs(g)<k*a: continue
            gs.append(abs(g)/1e-4)
            side=-np.sign(g); e=d.open.iloc[i+delay]
            if (e-fc)*side>=0: continue  # already filled
            seg=d.iloc[i+delay:i+delay+H]
            hit=(seg.low<=fc).any() if side<0 else (seg.high>=fc).any()
            ex=fc if hit else seg.close.iloc[-1]
            out.append({'entry_t':t[i],'exit_t':t[i],'net_pips':(ex-e)*side/1e-4-cost,'reason':'x','lot':1})
    return out,gs
for p,cost in [('AUDCAD',2.0),('CADCHF',2.5),('AUDNZD',2.5),('EURGBP',2.0)]:
    for delay in [0,1,2]:
        tr,gs=gapfade(p,cost,1.0,24,delay)
        print(p,'delay',delay,'median gap pips',np.median(gs).round(1),fmt(summarize(tr)) if len(tr)>10 else len(tr))
d=load1h('AUDCAD'); t=d.index; w=[t[i] for i in range(1,len(d)) if t[i]-t[i-1]>pd.Timedelta(hours=24)]
print(pd.Series([x.hour for x in w]).value_counts().head())
