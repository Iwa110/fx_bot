from base import *
import eng
ind,pip,cost=T.load_ind('AUDCAD'); cfg=T.make_cfg()
_,a=M.run_bt_tiered3(ind,pip,cost,cfg); _,b=eng.run(ind,pip,cost,cfg)
print(len(a),len(b), sum(t['net_pips'] for t in a), sum(t['net_pips'] for t in b))
