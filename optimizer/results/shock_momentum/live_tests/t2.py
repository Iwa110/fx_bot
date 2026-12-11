import sys; sys.path.insert(0,'/home/user/work/ev'); sys.path.insert(0,'/home/user/work/lv')
import numpy as np, pandas as pd
from t1 import df,o,c,ix,N,pf,Z,run
x=pd.read_pickle('/home/user/work/lv/base.pkl')
rw,z,gap=Z
# --- null: random bars, follow sign of prior 60-min move, hold 48, cost 3, no SL
s=np.sign(rw); valid=np.where(gap & ~np.isnan(z) & (np.arange(N)+49<N) & (s!=0))[0]
pn=np.full(N,np.nan); j=valid+1; pn[valid]=s[valid]*(c[j+47]-o[j])/0.01-3
yr=ix.year.values
rng=np.random.default_rng(7)
for name,msk,n,obs in (('IS',yr[valid]<=2021,(x.index.year<=2021).sum(),x[x.index.year<=2021].pips.sum()),
                       ('OOS',yr[valid]>=2022,(x.index.year>=2022).sum(),x[x.index.year>=2022].pips.sum())):
    pool=pn[valid[msk]]
    sims=np.array([rng.choice(pool,n,replace=False).sum() for _ in range(5000)])
    print(f'null {name}: n{n} obs {obs:.0f} null mean {sims.mean():.0f} p95 {np.percentile(sims,95):.0f} p={(sims>=obs).mean():.4f}')
# --- yearly, concentration, streaks
y=x.pips.groupby(x.index.year).agg(['count','sum',pf]); print(y.round(2).to_string())
srt=x.pips.sort_values(ascending=False)
for k in (3,5,10):
    r=x.pips.drop(srt.index[:k]); a=r[r.index.year<=2021];b=r[r.index.year>=2022]
    print(f'drop top{k}: IS PF{pf(a):.2f} OOS PF{pf(b):.2f} total {r.sum():.0f}')
sgn=(x.pips<0).astype(int).values; best=cur=0
for v in sgn: cur=cur+1 if v else 0; best=max(best,cur)
print('max losing streak',best,'worst trade',round(x.pips.min(),1),'mean loss',round(x.pips[x.pips<0].mean(),1),'win%',round((x.pips>0).mean()*100,1))
print('MAE pips p50/p90/max', np.percentile(x.mae,[50,90]).round(0), round(x.mae.max(),0))
cum=x.pips.cumsum(); dd=(cum.cummax()-cum); print('historic maxDD pips',round(dd.max(),0),'at',dd.idxmax())
# hour of day (UTC) and direction
print('by direction', x.groupby(np.sign(x.z)).pips.agg(['count','sum']).to_dict())
et=x.index.tz_localize('UTC').tz_convert('America/New_York')
rel=((et.minute.isin([25,30,35]))&(et.hour==8))|((et.minute.isin([55,0,5]))&(et.hour.isin([9,10,13,14])))
print('near US release slots: n',rel.sum(),'sum',round(x.pips[rel].sum(),0),' others n',(~rel).sum(),'sum',round(x.pips[~rel].sum(),0))
# --- MC monthly 3-mo blocks, cost 3 and 6
for cst in (3,6):
    xx=run(cost=cst,zz=Z)
    m=xx.pips.groupby(xx.index.to_period('M')).sum().reindex(pd.period_range('2016-01','2026-05',freq='M'),fill_value=0).values
    st=rng.integers(0,len(m)-2,(20000,4)); sims=np.stack([np.concatenate([m[a:a+3] for a in row]) for row in st])
    tot=sims.sum(1); cm=np.cumsum(sims,1); d=(np.maximum.accumulate(np.maximum(cm,0),1)-cm).max(1)
    print(f'MC cost{cst}: 12mo mean {tot.mean():.0f} p5 {np.percentile(tot,5):.0f} P(loss) {(tot<0).mean():.2f} DD95 {np.percentile(d,95):.0f} DD99 {np.percentile(d,99):.0f}')
x.to_csv('/home/user/work/lv/events.csv')
