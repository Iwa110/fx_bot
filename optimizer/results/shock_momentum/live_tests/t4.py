# Live code path: feed history through shock_monitor.compute_signal() for 2016-2026, apply the live
# cooldown/fire rule, then price the fired signals like the BT (next-bar open, 4h, SL 2x).
import sys, types
import numpy as np, pandas as pd
mt=types.ModuleType('MetaTrader5'); mt.TIMEFRAME_M5=5; mt.TIMEFRAME_H1=60; sys.modules['MetaTrader5']=mt
for p in ('/home/claude/fx_bot/vps','/home/user/work/ev','/home/user/work/lv'): sys.path.insert(0,p)
import shock_monitor as sm
from t1 import df,o,h,l,c,ix,N,pf,Z
ep=ix.as_unit('s').asi8
h1=df.close.resample('1h').last().dropna(); h1t=h1.index.as_unit('s').asi8; h1c=h1.values
cur={'t':0}
def rates(sym,tf,pos,n):
    t_now=cur['t']
    if tf==5:
        k=np.searchsorted(ep,t_now,side='right'); s=max(0,k-n); tt,cc=ep[s:k],c[s:k]
    else:
        k=np.searchsorted(h1t,t_now,side='right'); s=max(0,k-n); tt,cc=h1t[s:k],h1c[s:k]
    return np.rec.fromarrays([tt,cc],names='time,close')
mt.copy_rates_from_pos=rates
sm._rsym=lambda: 'USDJPY'
rw,z,gap=Z
cand=np.where(np.abs(np.nan_to_num(z))>=4.0)[0]
MODE=sys.argv[1] if len(sys.argv)>1 else 'wall'
fired=[]; last=-10**12; lasti=-10**9
for i in cand:
    if i+1>=N: continue
    cur['t']=ep[i+1]          # bar i+1 is forming -> last closed is i
    s=sm.compute_signal()
    if not s or not s['gap_ok'] or np.isnan(s['z']) or abs(s['z'])<sm.Z_TH: continue
    if MODE=='wall' and s['bar']-last<sm.COOL_SEC: continue
    if MODE=='bars' and i-lasti<288: continue
    last=s['bar']; lasti=i; fired.append((i,s['rw'],s['z']))
out=[]
for i,r,zz in fired:
    j=i+1
    if j+48>=N: continue
    sg=np.sign(r); e=o[j]; px=c[j+47]; sl=e-sg*2.0*abs(r)
    for t in range(j,j+48):
        if (sg>0 and l[t]<=sl) or (sg<0 and h[t]>=sl): px=sl;break
    out.append((ix[i],sg*(px-e)/0.01-3,zz))
L=pd.DataFrame(out,columns=['t','pips','z']).set_index('t')
B=pd.read_pickle('/home/user/work/lv/base.pkl')
for name,f in (('IS',lambda x:x[x.index.year<=2021]),('OOS',lambda x:x[x.index.year>=2022])):
    a,b=f(L).pips,f(B).pips
    print(f'{name}: live n{len(a)} PF{pf(a):.2f} sum{a.sum():.0f} | BT n{len(b)} PF{pf(b):.2f} sum{b.sum():.0f}')
sl,sb=set(L.index),set(B.index)
print('same bar',len(sl&sb),'live only',len(sl-sb),'BT only',len(sb-sl))
print('live only:',sorted(sl-sb)[:12]); print('BT only:',sorted(sb-sl)[:12])
L.to_pickle('/home/user/work/lv/live_'+MODE+'.pkl')
