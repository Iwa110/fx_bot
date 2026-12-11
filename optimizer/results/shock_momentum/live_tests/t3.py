# 1h approximation on Dukascopy USDJPY 2014-12..2026-12: calibrate vs 5m on overlap, then look at unseen spans.
import numpy as np, pandas as pd
d=pd.read_csv('/home/user/work/dk/USDJPY_1h_dukas.csv',parse_dates=['datetime']).set_index('datetime').sort_index()
d=d[~d.index.duplicated()]
o,c,h,l=d.open.values,d.close.values,d.high.values,d.low.values; ix=d.index
r=d.close.diff(); sig=r.rolling(480,min_periods=240).std().shift(1); z=(r/sig).values
gap=(ix.to_series().diff().dt.total_seconds().values<=3600)
def run(k=6,nb=4,cost=3,slm=2.0):
    out=[];last=pd.Timestamp('1900-01-01')
    for i in np.where(np.abs(np.nan_to_num(z))>=k)[0]:
        if ix[i]-last<pd.Timedelta(hours=24) or i+1+nb>=len(c) or not gap[i]: continue
        last=ix[i]; j=i+1; s=np.sign(r.iloc[i]); e=o[j]; px=c[j+nb-1]; sl=e-s*slm*abs(r.iloc[i])
        for t in range(j,j+nb):
            if (s>0 and l[t]<=sl) or (s<0 and h[t]>=sl): px=sl;break
        out.append((ix[i],s*(px-e)/0.01-cost,z[i]))
    return pd.DataFrame(out,columns=['t','pips','z']).set_index('t')
def pf(x):
    g=x[x>0].sum();b=-x[x<0].sum();return g/b if b>0 else np.inf
x=run()
for name,a,b in (('2015 (pre-5m)','2014-12-01','2015-12-10'),('overlap IS 2016-21','2016-01-01','2021-12-31'),
                 ('overlap OOS 2022-26/06','2022-01-01','2026-06-08'),('UNSEEN 2026-06-09..12-10','2026-06-09','2026-12-31')):
    s=x.loc[a:b].pips; print(f'1h {name}: n{len(s)} PF{pf(s):.2f} sum{s.sum():.0f}')
print(x.loc['2026-06-09':].round(2).to_string())
print(x.loc['2014-12-01':'2015-12-10'].round(2).to_string())
