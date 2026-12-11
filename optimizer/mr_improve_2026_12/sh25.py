import pandas as pd, numpy as np, glob
from mrx_setup import COST
def pf(s):
    g=s[s>0].sum(); l=-s[s<0].sum(); return g/l if l>0 else np.inf
rows=[]
for f in sorted(glob.glob('/home/user/work/dk/*.csv')):
    p=f.split('/')[-1][:6]; pip=0.01 if p.endswith('JPY') else 1e-4; cost=COST[p]+1
    d=pd.read_csv(f,parse_dates=[0],index_col=0); d=d[d.index>='2015-12-01']
    r=d.close-d.open; z=r/r.rolling(480,min_periods=240).std().shift(1)
    o=d.open.values;c=d.close.values;ix=d.index
    for k in (5,6):
        ev=[];last=-999
        for i in np.where(z.abs().values>=k)[0]:
            if i-last<24 or i+4>=len(d): continue
            last=i;s=np.sign(r.iloc[i]);ev.append((ix[i],s*(c[i+4]-o[i+1])/pip-cost))
        E=pd.Series(dict(ev)); a=E[E.index.year<=2021];b=E[E.index.year>=2022]
        rows.append((p,k,len(a),round(pf(a),2),len(b),round(pf(b),2)))
R=pd.DataFrame(rows,columns=['pair','k','nIS','IS','nOOS','OOS'])
print(R.pivot(index='pair',columns='k',values=['IS','OOS']).round(2).to_string())
