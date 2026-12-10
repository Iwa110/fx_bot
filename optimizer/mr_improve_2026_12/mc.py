from base import *
import eng
rng=np.random.default_rng(7)
def monthly(trades, jpy):
    s=pd.Series({t['exit_t']:t['net_pips']*jpy for t in trades})
    s.index=pd.DatetimeIndex(s.index)
    m=s.groupby(s.index.to_period('M')).sum()
    full=pd.period_range('2016-01','2026-11',freq='M')
    return m.reindex(full,fill_value=0.0)
def mc(m, horizon=12, block=3, paths=20000):
    x=m.to_numpy(); n=len(x); nb=int(np.ceil(horizon/block))
    starts=rng.integers(0,n-block+1,size=(paths,nb))
    seq=np.concatenate([x[starts+k][:,:,None] for k in range(block)],axis=2).reshape(paths,-1)[:,:horizon]
    eq=np.cumsum(seq,axis=1); peak=np.maximum.accumulate(np.concatenate([np.zeros((paths,1)),eq],axis=1),axis=1)[:,1:]
    dd=(peak-eq).max(axis=1)
    return dict(ann_mean=eq[:,-1].mean(),p_loss=(eq[:,-1]<0).mean(),dd95=np.percentile(dd,95),dd99=np.percentile(dd,99))
def report(name, trades, jpy):
    m=monthly(trades,jpy); r=mc(m); r5=mc(m,horizon=60)
    worst=min(t['net_pips'] for t in trades)*jpy
    eq=np.cumsum(m.to_numpy()); hist_dd=(np.maximum.accumulate(eq)-eq).max()
    print(f"{name:34s} 年平均{r['ann_mean']:>9,.0f} P(1年赤字){r['p_loss']:.3f} 1年DD95 {r['dd95']:>9,.0f} DD99 {r['dd99']:>9,.0f} | 5年DD99 {r5['dd99']:>9,.0f} | 実績DD {hist_dd:>9,.0f} 最大単発損 {worst:>9,.0f} 損月比率 {(m<0).mean():.2f}")
    return m
if __name__=='__main__':
    ind,pip,cost=T.load_ind('AUDCAD')
    out={}
    for name,co,ko in [('AUDCAD base z4.5/h48',{},{}),('AUDCAD h72',dict(max_hold=72),{}),('AUDCAD h60',dict(max_hold=60),{}),('AUDCAD h72+z5.0',dict(max_hold=72,z_stop=5.0),{}),('AUDCAD h72+nostop',dict(max_hold=72,z_stop=99),{}),('AUDCAD tier[0.3,0,-0.3]',{},dict(tp_tiers=[0.3,0,-0.3])),('AUDCAD cool6',{},dict(cool_bars=6))]:
        _,tr=eng.run(ind,pip,cost,T.make_cfg(vol_throttle_th=0.7,**co),**ko); out[name]=report(name,tr,1080)
    ind,pip,cost=T.load_ind('CADCHF')
    for name,ko in [('CADCHF base(B)',{}),('CADCHF cool3',dict(cool_bars=3)),('CADCHF cool6',dict(cool_bars=6)),('CADCHF cool12',dict(cool_bars=12)),('CADCHF cool24',dict(cool_bars=24)),('CADCHF rearm',dict(rearm=True))]:
        _,tr=eng.run(ind,pip,cost,T.make_cfg(z_stop=4.0,vol_throttle_th=0.9),tp_tiers=[0,0,1.5],**ko); out[name]=report(name,tr,1850)
        print('   ',fmt(summarize(tr)))
