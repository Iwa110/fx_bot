from mrx_setup import *
import mc as MCM
JPY={'NZDCAD':1080,'GBPNZD':880,'AUDCAD':1080,'CADCHF':1850,'EURUSD':1550}
def go(p,co,ko,dc=0):
    ind,pip,cost=T.load_ind(p); _,tr=eng.run(ind,pip,cost+dc,T.make_cfg(**co),**ko); return tr
for p in ():
    print('==',p)
    for ex,base,ko in [('A',dict(vol_throttle_th=0.7),{}),('B',dict(vol_throttle_th=0.9),dict(tp_tiers=[0,0,1.5]))]:
        for zs in (4.0,4.5,5.0,5.5):
            line=f' {ex} zs{zs}: '
            for mh in (48,72,96):
                s=summarize(go(p,dict(base,z_stop=zs,max_hold=mh),ko))
                ow=[v for y,v in s['wfo'].items() if y>=2022]
                line+=f"h{mh} {s['IS']['pf']:.2f}/{s['OOS']['pf']:.2f}/{min(ow):.2f}  "
            print(line)
    for nm,co,ko in [('A72',dict(vol_throttle_th=0.7,max_hold=72,z_stop=5.0),{}),('B',dict(z_stop=4.0,vol_throttle_th=0.9),dict(tp_tiers=[0,0,1.5]))]:
        print(' ',nm,fmt(summarize(go(p,co,ko))))

mon={'AUDCAD':MCM.monthly(go('AUDCAD',dict(vol_throttle_th=0.7,max_hold=72,z_stop=5.0),{}),1080),
     'CADCHF':MCM.monthly(go('CADCHF',dict(z_stop=4.0,vol_throttle_th=0.9),dict(tp_tiers=[0,0,1.5],cool_bars=6)),1850),
     'NZDCAD':MCM.monthly(go('NZDCAD',dict(z_stop=5.5,max_hold=72,vol_throttle_th=0.7),{}),1080),
     'GBPNZD':MCM.monthly(go('GBPNZD',dict(z_stop=5.5,max_hold=96,vol_throttle_th=0.9),dict(tp_tiers=[0,0,1.5])),880)}
M_=pd.DataFrame(mon).fillna(0)
print(M_.corr().round(2))
s1=summarize(go('GBPNZD',dict(z_stop=5.5,max_hold=96,vol_throttle_th=0.9),dict(tp_tiers=[0,0,1.5]),1.0)); print('GBPNZD Bzs5.5h96 cost+1',fmt(s1))
s0=summarize(go('GBPNZD',dict(z_stop=5.5,max_hold=96,vol_throttle_th=0.9),dict(tp_tiers=[0,0,1.5]))); print('GBPNZD Bzs5.5h96',fmt(s0))
for lab,cols in [('now2',['AUDCAD','CADCHF']),('+NZDCAD',['AUDCAD','CADCHF','NZDCAD']),('+GBPNZD',['AUDCAD','CADCHF','GBPNZD']),('all4',list(M_.columns))]:
    r=MCM.mc(M_[cols].sum(1)); print(lab,{k:(round(v) if k!='p_loss' else round(v,3)) for k,v in r.items()})
for c in M_.columns:
    r=MCM.mc(M_[c]); print(' solo',c,{k:(round(v) if k!='p_loss' else round(v,3)) for k,v in r.items()})
