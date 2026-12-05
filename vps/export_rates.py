"""
export_rates.py - Export the longest available M5 history from running MT5 terminals.

Read-only: no orders, no terminal settings changed. Connects by terminal path only
(no credentials are passed, so no account-change event fires in the terminal) and
only to terminals that are already running.

Output: <outdir>/<SYMBOL>_M5_<broker>.csv
  time   : MT5 server time as reported by the terminal (NOT converted)
  spread : MT5 bar spread field, in points
Must run in the logged-on interactive session (MT5 IPC does not work from SSH).

Usage:
  python export_rates.py --brokers oanda_live axiory --outdir <dir>
"""
import argparse
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_VPS = Path(r'C:\Users\Administrator\fx_bot\vps')
sys.path.insert(0, str(HERE))
if REPO_VPS.exists():
    sys.path.append(str(REPO_VPS))

import MetaTrader5 as mt5
import pandas as pd

from broker_config import BROKERS

CHUNK_DAYS = 90
MAX_EMPTY = 4          # consecutive empty chunks before giving up going further back
EARLIEST = datetime(2000, 1, 1, tzinfo=timezone.utc)


def connect(key):
    cfg = BROKERS[key]
    if not mt5.initialize(path=cfg['path']):
        print(f'[{key}] initialize failed: {mt5.last_error()}')
        return False
    acc = mt5.account_info()
    if cfg.get('login') and (acc is None or acc.login != cfg['login']):
        print(f'[{key}] account mismatch or unavailable')
        mt5.shutdown()
        return False
    return True


def find_symbol(base, key):
    suffix = BROKERS[key].get('symbol_suffix', '')
    for name in (base + suffix, base):
        info = mt5.symbol_info(name)
        if info is not None:
            if not info.visible:
                mt5.symbol_select(name, True)
            return name
    return None


def fetch_range(sym, start, end, retries=3):
    for _ in range(retries):
        r = mt5.copy_rates_range(sym, mt5.TIMEFRAME_M5, start, end)
        if r is not None and len(r):
            return r
        time.sleep(2)       # terminal downloads history asynchronously
    return None


def fetch_all(sym):
    frames = []
    # newest bars by position first, then walk backwards by date range
    for n in (500000, 200000, 100000, 50000):
        r = mt5.copy_rates_from_pos(sym, mt5.TIMEFRAME_M5, 0, n)
        if r is not None and len(r):
            print(f'  from_pos({n}) -> {len(r)} bars')
            frames.append(pd.DataFrame(r))
            break
    end = datetime.now(timezone.utc) + timedelta(days=1)
    empty = 0
    while end > EARLIEST and empty < MAX_EMPTY:
        start = end - timedelta(days=CHUNK_DAYS)
        r = fetch_range(sym, start, end)
        if r is None:
            empty += 1
        else:
            empty = 0
            frames.append(pd.DataFrame(r))
        end = start
    if not frames:
        return None
    df = pd.concat(frames).drop_duplicates('time').sort_values('time')
    df['time'] = pd.to_datetime(df['time'], unit='s')
    return df[['time', 'open', 'high', 'low', 'close', 'tick_volume', 'spread']]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--symbol', default='USDJPY')
    ap.add_argument('--brokers', nargs='+', default=['oanda_live', 'axiory'])
    ap.add_argument('--outdir', default=str(HERE.parent / 'data'))
    args = ap.parse_args()
    out = Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)

    for key in args.brokers:
        if not connect(key):
            continue
        try:
            sym = find_symbol(args.symbol, key)
            if sym is None:
                print(f'[{key}] symbol not found')
                continue
            print(f'[{key}] symbol={sym} maxbars={mt5.terminal_info().maxbars}')
            df = fetch_all(sym)
            if df is None:
                print(f'[{key}] no data: {mt5.last_error()}')
                continue
            # keep the broker label short in the file name (oanda_live -> oanda)
            path = out / f'{args.symbol}_M5_{key.replace("_live", "")}.csv'
            df.to_csv(path, index=False)
            print(f'[{key}] bars={len(df)} start={df["time"].iloc[0]} '
                  f'end={df["time"].iloc[-1]} -> {path}')
        finally:
            mt5.shutdown()
    print('[DONE]')


if __name__ == '__main__':
    main()
