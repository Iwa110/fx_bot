from base import *
import eng, itertools
res=[]
for pair,over in [('AUDCAD',dict(z_stop=4.5,vol_throttle_th=0.70)),('CADCHF',dict(z_stop=4.0,vol_throttle_th=0.90)),('AUDNZD',{})]:
    ind,pip,cost=T.load_ind(pair)
    exps=[('base',{},{})]
    for tz in [0.5,0.25,-0.25,-0.5]: exps.append((f'ztp{tz}',dict(z_tp=tz),{}))
    for tt in [[0.3,0,-0.3],[0.5,0,-0.5],[0,0,-0.3],[0.3,0.3,0],[0.5,0.25,0]]: exps.append((f'tier{tt}',{},dict(tp_tiers=tt)))
    exps+= [('rearm',{},dict(rearm=True)),('cool6',{},dict(cool_bars=6)),('cool12',{},dict(cool_bars=12)),('limit',{},dict(limit_entry=True))]
    for mh in [24,36,72,96]: exps.append((f'hold{mh}',dict(max_hold=mh),{}))
    for zs in [4.0,5.0,5.5,99]: exps.append((f'zstop{zs}',dict(z_stop=zs),{}))
    for name,co,ko in exps:
        cfg=T.make_cfg(**{**over,**co}); _,tr=eng.run(ind,pip,cost,cfg,**ko); s=summarize(tr)
        print(pair,f'{name:22s}',fmt(s))
