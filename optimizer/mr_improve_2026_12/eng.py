"""Extended copy of dynamic_lot_mr_bt.run_bt_tiered3 (exit A only) with optional knobs.
Defaults reproduce the original engine exactly."""
import numpy as np
from base import M

def run(df, pip, cost, cfg, tp_tiers=None, rearm=False, cool_bars=0, limit_entry=False):
    o=df['open'].to_numpy(); h=df['high'].to_numpy(); l=df['low'].to_numpy(); c=df['close'].to_numpy()
    ma=df['ma'].to_numpy(); sd=df['sd'].to_numpy(); z=df['z'].to_numpy(); ap=df['atr_pct'].to_numpy()
    idx=df.index; n=len(df)
    zt=cfg['z_tiers']; lt=cfg['lot_tiers']; z_tp=cfg['z_tp']; z_stop=cfg['z_stop']; mh=cfg['max_hold']
    vth=cfg.get('vol_throttle_th',1.01); vm=cfg.get('vol_throttle_mult',1.0)
    z_in=zt[0]; trades=[]; i=M.z_warmup(df); armed=True; last_exit=-10**9
    while i < n-1:
        zi=z[i]
        if np.isnan(zi) or np.isnan(sd[i]) or sd[i]<=0: i+=1; continue
        if rearm and not armed:
            if abs(zi)<z_in: armed=True
            i+=1; continue
        if i-last_exit < cool_bars: i+=1; continue
        if limit_entry:
            # touch of level from bar i-1 during bar i
            if i<1 or np.isnan(ma[i-1]) or np.isnan(sd[i-1]) or sd[i-1]<=0: i+=1; continue
            up=ma[i-1]+z_in*sd[i-1]; dn=ma[i-1]-z_in*sd[i-1]
            if h[i]>=up and l[i]<=dn: i+=1; continue
            if h[i]>=up: side='short'; px=max(up,o[i])
            elif l[i]<=dn: side='long'; px=min(dn,o[i])
            else: i+=1; continue
            tm = vm if (i>=1 and not np.isnan(ap[i-1]) and ap[i-1]>=vth) else 1.0
            e1=i; j0=i+1
        else:
            side='short' if zi>=z_in else ('long' if zi<=-z_in else None)
            if side is None: i+=1; continue
            tm = vm if (not np.isnan(ap[i]) and ap[i]>=vth) else 1.0
            e1=i+1; px=o[e1]; j0=e1
        legs=[{'price':px,'lot':lt[0]*tm,'tier':0,'open':True}]
        nt=1; realized=0.0; ex_px=ex_i=reason=None
        j=j0 if limit_entry else e1
        while j<n:
            ref=j-1; mref,sref=ma[ref],sd[ref]
            valid=not(np.isnan(mref) or np.isnan(sref) or sref<=0)
            if valid:
                newlegs=[]
                if limit_entry:
                    while nt<len(zt):
                        thr=zt[nt]; lvl = mref+thr*sref if side=='short' else mref-thr*sref
                        touch = h[j]>=lvl if side=='short' else l[j]<=lvl
                        if not touch: break
                        fp = max(lvl,o[j]) if side=='short' else min(lvl,o[j])
                        newlegs.append({'price':fp,'lot':lt[nt]*tm,'tier':nt,'open':True}); nt+=1
                elif j>e1:
                    zp=z[j-1]
                    while nt<len(zt):
                        thr=zt[nt]
                        if not ((side=='short' and zp>=thr) or (side=='long' and zp<=-thr)): break
                        legs.append({'price':o[j],'lot':lt[nt]*tm,'tier':nt,'open':True}); nt+=1
                if side=='short':
                    sl_px=mref+z_stop*sref; hit_sl=h[j]>=sl_px
                else:
                    sl_px=mref-z_stop*sref; hit_sl=l[j]<=sl_px
                if hit_sl:
                    legs+=newlegs; ex_px,ex_i,reason=sl_px,j,'zstop'; break
                # take profit (per-tier or whole)
                tps = tp_tiers if tp_tiers is not None else [z_tp]*len(zt)
                closed_any=False
                for leg in legs:
                    if not leg['open']: continue
                    tz=tps[leg['tier']]
                    if side=='short':
                        tpx=mref+tz*sref; hit=l[j]<=tpx
                    else:
                        tpx=mref-tz*sref; hit=h[j]>=tpx
                    if hit:
                        g=(leg['price']-tpx) if side=='short' else (tpx-leg['price'])
                        realized+=(g/pip-cost)*leg['lot']; leg['open']=False; closed_any=True
                if closed_any:
                    # conservative: limit fills in a bar where TP hit are dropped
                    pass
                else:
                    legs+=newlegs
                if not any(lg['open'] for lg in legs):
                    ex_px,ex_i,reason=None,j,'tp'; break
            if j-e1>=mh:
                k=min(j+1,n-1); ex_px,ex_i,reason=o[k],k,'time'; break
            j+=1
        if ex_i is None: ex_px,ex_i,reason=c[-1],n-1,'eod'
        net=realized; tot=sum(lg['lot'] for lg in legs)
        for lg in legs:
            if lg['open']:
                g=(lg['price']-ex_px) if side=='short' else (ex_px-lg['price'])
                net+=(g/pip-cost)*lg['lot']
        trades.append({'side':side,'entry_t':idx[e1],'exit_t':idx[ex_i],'n_legs':len(legs),'lot':tot,
                       'hold_bars':int(ex_i-e1),'net_pips':net,'reason':reason})
        if reason in ('zstop','time'):
            armed=False if rearm else True; last_exit=ex_i
        i=ex_i+1
    return M._metrics(trades), trades
