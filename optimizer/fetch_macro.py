"""
fetch_macro.py - Download macro inputs for rate_diff_bt.py into data/macro/.

  DGS2.csv / DGS3MO.csv : FRED US 2Y / 3M constant maturity yields
  jgbcm_all.csv / jgbcm.csv : MOF JGB yields (Shift-JIS, Japanese era dates)
  jp_yields.csv : parsed JP 1Y / 2Y (western dates, '-' forward filled)
  USDJPY_D1_yf.csv : yfinance JPY=X daily (raw, see rate_diff_bt.load_price)

If a download is rejected the script stops and lists the files to place by hand.
Manually placed raw files can be parsed with --offline.

Usage:
  python optimizer/fetch_macro.py [--offline]
"""

import argparse
import io
import sys
import urllib.request
from pathlib import Path

import pandas as pd

MACRO_DIR = Path(__file__).resolve().parent.parent / 'data' / 'macro'
PRICE_FILE = 'USDJPY_D1_yf.csv'
PRICE_START = '2008-01-01'

SOURCES = {
    'DGS2.csv': 'https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS2',
    'DGS3MO.csv': 'https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS3MO',
    'jgbcm_all.csv': 'https://www.mof.go.jp/jgbs/reference/interest_rate/data/jgbcm_all.csv',
    'jgbcm.csv': 'https://www.mof.go.jp/jgbs/reference/interest_rate/jgbcm.csv',
}

ERA_BASE = {'S': 1925, 'H': 1988, 'R': 2018}


def manual_help(failed, err):
    print('[STOP] download failed: %s (%s)' % (failed, err))
    print('Place these files by hand in %s, then rerun with --offline:' % MACRO_DIR)
    for name, url in SOURCES.items():
        print('  %-14s %s' % (name, url))
    print('  %-14s yfinance JPY=X, interval=1d, start=%s' % (PRICE_FILE, PRICE_START))
    sys.exit(1)


def download():
    MACRO_DIR.mkdir(parents=True, exist_ok=True)
    for name, url in SOURCES.items():
        try:
            with urllib.request.urlopen(url, timeout=90) as r:
                body = r.read()
        except Exception as e:  # network refusal must stop the run
            manual_help(name, e)
        (MACRO_DIR / name).write_bytes(body)
        print('saved %s (%d bytes)' % (name, len(body)))
    try:
        import yfinance as yf
        d = yf.download('JPY=X', start=PRICE_START, interval='1d',
                        progress=False, auto_adjust=False)
        if d.empty:
            raise RuntimeError('empty result')
    except Exception as e:
        manual_help(PRICE_FILE, e)
    if isinstance(d.columns, pd.MultiIndex):
        d.columns = d.columns.get_level_values(0)
    d.index.name = 'Date'
    d[['Open', 'High', 'Low', 'Close']].to_csv(MACRO_DIR / PRICE_FILE)
    print('saved %s (%d rows)' % (PRICE_FILE, len(d)))


def wareki_to_date(s):
    """'R8.12.3' -> Timestamp(2026-12-03). Returns NaT for non-date rows."""
    s = str(s).strip()
    if not s or s[0] not in ERA_BASE:
        return pd.NaT
    y, m, d = s[1:].split('.')
    return pd.Timestamp(ERA_BASE[s[0]] + int(y), int(m), int(d))


def parse_mof(path):
    text = path.read_bytes().decode('cp932')
    df = pd.read_csv(io.StringIO(text), skiprows=1, dtype=str)
    out = df.iloc[:, [1, 2]].apply(pd.to_numeric, errors='coerce')  # '-' -> NaN
    out.columns = ['JP1Y', 'JP2Y']
    out.index = df.iloc[:, 0].map(wareki_to_date)
    out.index.name = 'date'
    return out[out.index.notna()]


def build_jp():
    jp = pd.concat([parse_mof(MACRO_DIR / 'jgbcm_all.csv'),
                    parse_mof(MACRO_DIR / 'jgbcm.csv')])
    jp = jp[~jp.index.duplicated(keep='last')].sort_index().ffill()
    jp.to_csv(MACRO_DIR / 'jp_yields.csv')
    print('saved jp_yields.csv (%s .. %s)' % (jp.index[0].date(), jp.index[-1].date()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--offline', action='store_true', help='parse local files only')
    if not ap.parse_args().offline:
        download()
    build_jp()


if __name__ == '__main__':
    main()
