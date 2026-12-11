import sys, types, os, tempfile
import numpy as np
mt=types.ModuleType('MetaTrader5')
for k,v in dict(TIMEFRAME_M5=5,TIMEFRAME_H1=60,ORDER_TYPE_BUY=0,ORDER_TYPE_SELL=1,TRADE_ACTION_DEAL=1,ORDER_TIME_GTC=0,ORDER_FILLING_IOC=1,TRADE_RETCODE_DONE=10009).items(): setattr(mt,k,v)
sys.modules['MetaTrader5']=mt
sys.path.insert(0,'/home/claude/fx_bot/vps')
import shock_monitor as sm
tmp=tempfile.mkdtemp(); sm.LOG_FILE=os.path.join(tmp,'l.txt'); sm._STATE_FILE=os.path.join(tmp,'s.json')
T0=1_700_000_000//300*300
# M5 timeline: 400 bars, then a 48h weekend gap, then 400 bars
tl=np.concatenate([T0+np.arange(400)*300, T0+400*300+48*3600+np.arange(400)*300])
jump_at={350, 420}           # bar indexes where a +1.0 jump completes (window of 12 bars)
px=np.full(len(tl),150.0)
for j in sorted(jump_at): px[j:]+=1.0
clock={'k':349}              # index of the forming bar
rng=np.random.default_rng(0); h1c=150+np.cumsum(rng.normal(0,0.1,600))
def recs(t,c):
    a=np.zeros(len(t),dtype=[('time','i8'),('close','f8')]); a['time']=t; a['close']=c; return a
def rates(sym,tf,pos,n):
    k=clock['k']
    if tf==60:
        t=tl[k]-np.arange(600)[::-1]*3600; return recs(t,h1c)[-n:]
    return recs(tl[:k+1],px[:k+1])[-n:]
class O: pass
positions=[]; deals=[]
def order_send(req):
    r=O(); r.retcode=10009
    if 'position' in req: positions.clear()
    else:
        p=O(); p.magic=req['magic']; p.type=req['type']; p.time=tl[clock['k']]; p.ticket=1; p.volume=req['volume']; p.profit=0.0; positions.append(p)
        print('ORDER at bar',clock['k'],'vol',req['volume'])
    return r
def tick(sym):
    t=O(); t.bid=151.0; t.ask=151.02; t.time=tl[clock['k']]; return t
def info(sym):
    i=O(); i.point=0.001; i.digits=3; i.volume_step=0.01; i.volume_min=0.01; return i
mt.copy_rates_from_pos=rates; mt.order_send=order_send; mt.symbol_info_tick=tick; mt.symbol_info=info
mt.positions_get=lambda symbol=None: list(positions)
mt.history_deals_get=lambda a,b,group=None: list(deals)
def run_until(kmax):
    def fake_sleep(_):
        clock['k']+=1
        if clock['k']>=kmax: raise SystemExit
    sm.time.sleep=fake_sleep
    try: sm.main_loop()
    except SystemExit: pass
print('--- demo: signal at 350 fires; jump at 420 is 69 bars later (after 48h weekend) -> must be cooldown')
run_until(430)
log=open(sm.LOG_FILE).read(); print('\n'.join(x for x in log.splitlines() if 'heartbeat' not in x))
print('--- live: hard stop after -45k realized')
os.remove(sm.LOG_FILE); os.remove(sm._STATE_FILE); positions.clear()
sm.IS_LIVE=True; sm.LOT=0.1
st=dict(sm._STATE_DEFAULTS); st['live_start_epoch']=int(tl[0]); sm.save_state(st)
def deal(t,p):
    d=O(); d.magic=sm.MAGIC; d.entry=1; d.time=t; d.profit=p; d.swap=0.0; d.commission=0.0; d.fee=0.0; return d
deals[:]=[deal(tl[10],5000.0),deal(tl[20],-30000.0),deal(tl[30],-20000.0)]
clock['k']=349; run_until(355)
print(open(sm.LOG_FILE).read())
print('--- live refused for pair without lot')
sm.LIVE_LOT_PER_PAIR.clear(); sm.is_live_broker=lambda b: True; sys.argv=['x','--broker','oanda_live']; sm.main()
print(open(sm.LOG_FILE).read().splitlines()[-1])
