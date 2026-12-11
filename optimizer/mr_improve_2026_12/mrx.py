from base import *
import eng
COST={'NZDCAD':3.0,'AUDCHF':2.5,'NZDCHF':3.5,'GBPCHF':3.0,'EURCHF':2.0,'EURCAD':2.5,'GBPCAD':3.5,'EURAUD':2.5,
      'EURNZD':3.5,'GBPAUD':3.5,'GBPNZD':4.5,'EURUSD':1.0,'GBPUSD':1.5,'AUDUSD':1.2,'NZDUSD':1.5,'USDCAD':1.5,
      'USDCHF':1.5,'USDJPY':1.0,'CHFJPY':2.5,'GBPJPY':2.5,'NZDJPY':2.0,'AUDCAD':2.0,'CADCHF':2.5,'AUDNZD':2.5,'EURGBP':2.0}
for p,c in COST.items():
    T.LS.PAIR_META[p]={'pip':0.01 if p.endswith('JPY') else 1e-4,'cost_pips':c}
CF={'A':(dict(vol_throttle_th=0.7),{}),'A72':(dict(vol_throttle_th=0.7,max_hold=72,z_stop=5.0),{}),
    'B':(dict(z_stop=4.0,vol_throttle_th=0.9),dict(tp_tiers=[0,0,1.5])),'Bc6':(dict(z_stop=4.0,vol_throttle_th=0.9),dict(tp_tiers=[0,0,1.5],cool_bars=6))}
rows=[]
for p in COST:
    ind,pip,cost=T.load_ind(p)
    for nm,(co,ko) in CF.items():
        r={}
        for dc in (0,1.0):
            _,tr=eng.run(ind,pip,cost+dc,T.make_cfg(**co),**ko); s=summarize(tr)
            r[dc]=s
        s=r[0]; ow=[v for y,v in s['wfo'].items() if y>=2022]
        rows.append(dict(pair=p,cfg=nm,nIS=s['IS']['n'],IS=s['IS']['pf'],nOOS=s['OOS']['n'],OOS=s['OOS']['pf'],
             wfoMin=min(ow),IS_c1=r[1.0]['IS']['pf'],OOS_c1=r[1.0]['OOS']['pf'],ddOOS=s['OOS']['max_dd_pips'],netOOS=s['OOS']['net_pips']))
    print(p,'done',flush=True)
R=pd.DataFrame(rows).round(2); R.to_csv('mrx_25pairs.csv',index=False)
R['pass']=(R.IS>=1.1)&(R.OOS>=1.2)&(R.wfoMin>=0.9)&(R.IS_c1>=1.0)&(R.OOS_c1>=1.1)
print(R.to_string(index=False))
