from base import *
import eng
COST={'NZDCAD':3.0,'AUDCHF':2.5,'NZDCHF':3.5,'GBPCHF':3.0,'EURCHF':2.0,'EURCAD':2.5,'GBPCAD':3.5,'EURAUD':2.5,
      'EURNZD':3.5,'GBPAUD':3.5,'GBPNZD':4.5,'EURUSD':1.0,'GBPUSD':1.5,'AUDUSD':1.2,'NZDUSD':1.5,'USDCAD':1.5,
      'USDCHF':1.5,'USDJPY':1.0,'CHFJPY':2.5,'GBPJPY':2.5,'NZDJPY':2.0,'AUDCAD':2.0,'CADCHF':2.5,'AUDNZD':2.5,'EURGBP':2.0}
for p,c in COST.items():
    T.LS.PAIR_META[p]={'pip':0.01 if p.endswith('JPY') else 1e-4,'cost_pips':c}
