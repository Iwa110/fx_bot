from base import *
import eng, mc as MCM
import os
LSd=os.path.join(os.environ.get('FX_BOT_DIR', '.'), 'data') + '/'
def load1h(p):
    d=pd.read_csv(LSd+f'{p}_1h_dukas.csv',index_col=0,parse_dates=True); d.index=pd.to_datetime(d.index,utc=True)
    return d[['open','high','low','close']].astype(float)
def hl_from_oc(d):
    d=d.copy(); d['high']=d[['open','close']].max(axis=1); d['low']=d[['open','close']].min(axis=1); return d
def to4h(d):
    return d.resample('4h').agg({'open':'first','high':'max','low':'min','close':'last'}).dropna()
def ind_of(d4): return M.add_indicators(d4.copy(),40,14,500,5,7)
A=load1h('AUDCAD'); N=load1h('AUDNZD'); C=load1h('CADCHF')
ix=A.index.intersection(N.index).intersection(C.index)
A,N,C=A.loc[ix],N.loc[ix],C.loc[ix]
syn={}
syn['NZDCAD']=pd.DataFrame({'open':A.open/N.open,'close':A.close/N.close})
syn['AUDCHF']=pd.DataFrame({'open':A.open*C.open,'close':A.close*C.close})
syn['NZDCHF']=pd.DataFrame({'open':A.open*C.open/N.open,'close':A.close*C.close/N.close})
for k in syn: syn[k]=hl_from_oc(syn[k])
if __name__=='__main__':
    # bias check: real AUDCAD with oc-only high/low
    for lab,d in [('AUDCAD real',load1h('AUDCAD')),('AUDCAD oc-approx',hl_from_oc(load1h('AUDCAD')))]:
        ind=ind_of(to4h(d)); _,tr=eng.run(ind,1e-4,2.0,T.make_cfg()); print(lab,fmt(summarize(tr)))
    for lab,d in [('CADCHF real B',load1h('CADCHF')),('CADCHF oc-approx B',hl_from_oc(load1h('CADCHF')))]:
        ind=ind_of(to4h(d)); _,tr=eng.run(ind,1e-4,2.5,T.make_cfg(z_stop=4.0,vol_throttle_th=0.9),tp_tiers=[0,0,1.5]); print(lab,fmt(summarize(tr)))
    for p,d in syn.items():
        ind=ind_of(to4h(d))
        for lab,co,ko in [('A canon',{},{}),('A h72',dict(max_hold=72),{}),('B canon',dict(z_stop=4.0,vol_throttle_th=0.9),dict(tp_tiers=[0,0,1.5])),('B cool6',dict(z_stop=4.0,vol_throttle_th=0.9),dict(tp_tiers=[0,0,1.5],cool_bars=6))]:
            _,tr=eng.run(ind,1e-4,3.0,T.make_cfg(**co),**ko); print(p,f'{lab:9s}',fmt(summarize(tr)))
