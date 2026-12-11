import pandas as pd, numpy as np, os
D='/home/claude/fx_bot/data'
def load5(p):
    c=f'/home/user/work/ev/{p}.pkl'
    if os.path.exists(c): return pd.read_pickle(c)
    df=pd.read_csv(f'{D}/{p}_5m_10y.csv.gz',parse_dates=['datetime']).set_index('datetime').sort_index()
    df=df[~df.index.duplicated()]
    df.to_pickle(c); return df
