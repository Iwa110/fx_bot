# Deep tests for USDJPY shock momentum before live promotion.
import sys; sys.path.insert(0,'/home/user/work/ev')
import numpy as np, pandas as pd
from load import load5
df=load5('USDJPY'); o=df.open.values;h=df.high.values;l=df.low.values;c=df.close.values;ix=df.index
N=len(c); P=0.01
def pf(x):
    x=np.asarray(x); g=x[x>0].sum(); b=-x[x<0].sum(); return g/b if b>0 else np.inf
def zser(win=12,L=480):
    rw=df.close-df.close.shift(win)
    hr=(df.close-df.close.shift(12))[ix.minute==55]
    sig=hr.rolling(L,min_periods=L//2).std().reindex(ix,method='ffill').shift(1)*np.sqrt(win/12)
    gap=(ix.to_series().diff(win).dt.total_seconds().values<=win*5*60+600)
    return rw.values, (rw/sig).values, gap
def run(k=6,nb=48,slm=2.0,cost=3,cool=288,win=12,L=480,delay=0,zz=None):
    rw,z,gap=zz if zz is not None else zser(win,L)
    out=[];last=-10**9
    for i in np.where(np.abs(np.nan_to_num(z))>=k)[0]:
        if i-last<cool or i+1+delay+nb>=N or not gap[i]: continue
        last=i; j=i+1+delay; s=np.sign(rw[i]); e=o[j]; px=c[j+nb-1]; sl=e-s*slm*abs(rw[i]) if slm else None
        mae=0.0
        for t in range(j,j+nb):
            adv=(e-l[t]) if s>0 else (h[t]-e); mae=max(mae,adv)
            if sl is not None and ((s>0 and l[t]<=sl) or (s<0 and h[t]>=sl)): px=sl;break
        out.append((ix[i],s*(px-e)/P-cost,z[i],mae/P))
    return pd.DataFrame(out,columns=['t','pips','z','mae']).set_index('t')
def split(x):
    a=x[x.index.year<=2021].pips;b=x[x.index.year>=2022].pips
    return f'IS n{len(a)} PF{pf(a):.2f} sum{a.sum():.0f} | OOS n{len(b)} PF{pf(b):.2f} sum{b.sum():.0f}'
Z=zser()
base=run(zz=Z); base.to_pickle('/home/user/work/lv/base.pkl')
print('== cost'); 
for cst in (2,3,4,6,8): print(cst, split(run(cost=cst,zz=Z)))
print('== entry delay (5m bars), cost 3')
for d in (0,1,2,3,6): print(d, split(run(delay=d,zz=Z)))
print('== hold x k (OOS PF / IS PF), cost 3')
for k in (5,5.5,6,6.5,7,8):
    row=[]
    for nb in (24,36,48,60,72):
        x=run(k=k,nb=nb,zz=Z); a=x[x.index.year<=2021].pips;b=x[x.index.year>=2022].pips
        row.append(f'{pf(a):.2f}/{pf(b):.2f}')
    print(k,' '.join(row))
print('== window / sigma lookback, k6 h4')
for win in (6,12,24):
    for L in (240,480,960):
        print(win,L,split(run(win=win,L=L,zz=zser(win,L))))
print('== SL mult')
for s in (None,1.0,1.5,2.0,3.0): print(s, split(run(slm=s,zz=Z)))
