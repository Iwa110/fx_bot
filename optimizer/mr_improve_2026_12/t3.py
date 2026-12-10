from base import *
import eng
ind,pip,cost=T.load_ind('CADCHF')
_,a=M.run_bt_tiered3(ind,pip,cost,T.make_cfg(exit_mode='B',z_stop=4.0,vol_throttle_th=0.9))
_,b=eng.run(ind,pip,cost,T.make_cfg(z_stop=4.0,vol_throttle_th=0.9),tp_tiers=[0,0,1.5])
print('orig B',fmt(summarize(a))); print('mine B',fmt(summarize(b)))
rows=[]
for pair,over,tt in [('AUDCAD',dict(vol_throttle_th=0.70),None),('CADCHF',dict(vol_throttle_th=0.90),[0,0,1.5]),('AUDNZD',{},None)]:
    ind,pip,cost=T.load_ind(pair)
    for zs in [4.0,4.5,5.0,5.5,6.0,99]:
        for mh in [48,60,72,96]:
            for cb in [0,6]:
                _,tr=eng.run(ind,pip,cost,T.make_cfg(**over,z_stop=zs,max_hold=mh),tp_tiers=tt,cool_bars=cb)
                s=summarize(tr)
                oosw=[v for y,v in s['wfo'].items() if y>=2022]
                rows.append(dict(pair=pair,zs=zs,mh=mh,cb=cb,is_pf=s['IS']['pf'],oos_pf=s['OOS']['pf'],wfo=min(oosw),
                  is_dd=s['IS']['max_dd_pips'],oos_dd=s['OOS']['max_dd_pips'],full_net=s['full']['net_pips'],full_dd=s['full']['max_dd_pips'],n=s['full']['n']))
df=pd.DataFrame(rows); df.to_csv('grid_zs_mh.csv',index=False)
pd.set_option('display.width',200)
for p in ['AUDCAD','CADCHF','AUDNZD']:
    d=df[df.pair==p]
    for cb in [0,6]:
        print(p,'cool',cb)
        print(d[d.cb==cb].pivot(index='zs',columns='mh',values='is_pf').round(2).astype(str)+' / '+d[d.cb==cb].pivot(index='zs',columns='mh',values='oos_pf').round(2).astype(str)+' / '+d[d.cb==cb].pivot(index='zs',columns='mh',values='wfo').round(2).astype(str))
