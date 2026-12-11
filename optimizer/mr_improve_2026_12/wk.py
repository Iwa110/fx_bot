from base import *
import eng
for pair,over,tt in [('AUDCAD',dict(vol_throttle_th=0.7),None),('AUDCAD',dict(vol_throttle_th=0.7,max_hold=72,z_stop=5.0),None),('CADCHF',dict(z_stop=4.0,vol_throttle_th=0.9),[0,0,1.5])]:
    ind,pip,cost=T.load_ind(pair)
    gap=pd.Series(ind.index,index=ind.index).diff()>pd.Timedelta(hours=24)
    first=set(ind.index[gap])
    _,tr=eng.run(ind,pip,cost,T.make_cfg(**over),tp_tiers=tt)
    wk=[t for t in tr if t['entry_t'] in first]
    print(pair,over,'trades',len(tr),'week-open entries',len(wk),'net of those',round(sum(t['net_pips'] for t in wk)),'total',round(sum(t['net_pips'] for t in tr)))
