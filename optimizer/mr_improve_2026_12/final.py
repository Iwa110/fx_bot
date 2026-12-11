from base import *
import eng, mc as MCM
cfgs={'AUDCAD 現行':('AUDCAD',dict(vol_throttle_th=0.7),{} ,1080),
      'AUDCAD 案(h72+z5.0)':('AUDCAD',dict(vol_throttle_th=0.7,max_hold=72,z_stop=5.0),{},1080),
      'CADCHF 現行':('CADCHF',dict(z_stop=4.0,vol_throttle_th=0.9),dict(tp_tiers=[0,0,1.5]),1850),
      'CADCHF 案(cool6)':('CADCHF',dict(z_stop=4.0,vol_throttle_th=0.9),dict(tp_tiers=[0,0,1.5],cool_bars=6),1850)}
mon={}
for name,(p,co,ko,jpy) in cfgs.items():
    ind,pip,cost=T.load_ind(p)
    for dc in [0,1.0]:
        _,tr=eng.run(ind,pip,cost+dc,T.make_cfg(**co),**ko)
        print(f'{name} cost+{dc}',fmt(summarize(tr)))
        if dc==0: mon[name]=MCM.monthly(tr,jpy)
print('corr AUDCAD案 vs CADCHF案 monthly', np.corrcoef(mon['AUDCAD 案(h72+z5.0)'],mon['CADCHF 案(cool6)'])[0,1].round(3))
for lab,a,b in [('バスケット 現行',mon['AUDCAD 現行'],mon['CADCHF 現行']),('バスケット 案',mon['AUDCAD 案(h72+z5.0)'],mon['CADCHF 案(cool6)'])]:
    m=a+b; r=MCM.mc(m); r5=MCM.mc(m,60)
    print(lab, {k:round(v) if k!='p_loss' else round(v,3) for k,v in r.items()}, '5yDD99',round(r5['dd99']))
