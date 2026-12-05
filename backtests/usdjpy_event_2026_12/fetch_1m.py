import sys, time, datetime as dt
import pandas as pd
import dukascopy_python as d
out = sys.argv[1]
start = dt.datetime(2026,7,16,12,0,tzinfo=dt.timezone.utc)
end = dt.datetime(2026,12,1,0,0,tzinfo=dt.timezone.utc)
parts=[]
cur=start
while cur<end:
    nxt=min(cur+dt.timedelta(days=7),end)
    for a in range(4):
        try:
            df=d.fetch('USD/JPY',d.INTERVAL_MIN_1,d.OFFER_SIDE_BID,cur,nxt); break
        except Exception as e:
            print('retry',cur,e,flush=True); time.sleep(5*(a+1)); df=None
    if df is not None and len(df):
        df.index=df.index.tz_localize(None); parts.append(df)
    print(cur, 0 if df is None else len(df), flush=True)
    cur=nxt
pd.concat(parts).rename_axis('datetime').to_csv(out)
