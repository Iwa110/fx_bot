"""
rate_diff_bt.py - US2Y-JP2Y spread vs USDJPY daily backtest.

A (mean reversion): rolling W-day OLS log(USDJPY) ~ spread, fade the residual
  z-score when |z| > E. Exit: z crosses 0, or held H bars, or SL = ATR(20) * K.
  After an SL / time exit a new entry waits until |z| < E again (re-arm).
B (trend confirm): hold the direction in which the k-day spread change and the
  k-day USDJPY return agree; flat when they disagree.

Timing: yfinance JPY=X row t opens at 00:00 UTC of day t and its High/Low cover
day t, but since 2011 its 'Close' repeats the 00:00 price. The real close of day
t is therefore Open(t+1). A signal for day t uses closes and rates dated <= t-1
and fills at Open(t). 'lag1' re-runs a config with one extra day of delay.

PnL is a fraction of entry notional (1x). Costs: 0.5 pip per round trip, daily
swap long = (US3M - JP1Y - 1%) / 365, short = (JP1Y - US3M - 1%) / 365.
Top 5 configs are ranked by IS Sharpe only (OOS is never used to select).

Run fetch_macro.py first. Output: optimizer/results/rate_diff/
Usage:
  python optimizer/rate_diff_bt.py
"""

import itertools
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
MACRO = ROOT / 'data' / 'macro'
OUT = Path(__file__).resolve().parent / 'results' / 'rate_diff'

IS_WIN = ('2010-01-01', '2019-12-31')
OOS_WIN = ('2020-01-01', '2100-01-01')
CORR_FROM = '2024-04-01'
SPREAD_JPY = 0.005
SWAP_MARKUP = 1.0  # percent per year
ATR_N = 20
# written after reviewing the 2026-12-05 run; revisit if the data or logic changes
OBSERVATIONS = '\n'.join([
    '1. 不採用: IS合格は26構成中0 (IS Sharpe最大0.34 / 基準0.8)。上位のA戦略はOOSで全て負け '
    '(2022-24のトレンドに逆張り)。',
    '2. B k60のOOS合格は2022年(+24%)頼み。2022を除くOOSはPF1.19 / Sharpe0.18で不合格。',
    '3. JP2Yは2021年までほぼ固定、2022-24も日次変化の標準偏差がUS2Yの約1/6で、'
    'この期間の金利差は実質US2Yのシグナル。',
])
GRID_A = list(itertools.product([120, 250], [1.5, 2.0, 2.5], [10, 20], [2, 3]))
GRID_B = [20, 60]


# --- data -------------------------------------------------------------------
def load_price():
    d = pd.read_csv(MACRO / 'USDJPY_D1_yf.csv', index_col=0, parse_dates=True).dropna()
    # Jan 1 / Dec 25 rows are holiday quotes with bad ticks (e.g. 2024-12-25 low 146).
    d = d[~(((d.index.month == 1) & (d.index.day == 1))
            | ((d.index.month == 12) & (d.index.day == 25)))].copy()
    d['yf_close'] = d['Close']
    d['Close'] = d['Open'].shift(-1).fillna(d['Close'])
    d['High'] = d[['High', 'Open']].max(axis=1)
    d['Low'] = d[['Low', 'Open']].min(axis=1)
    return d


def load_series(name):
    s = pd.read_csv(MACRO / (name + '.csv'), index_col=0, parse_dates=True)[name]
    return pd.to_numeric(s, errors='coerce').dropna()


def load_all():
    px = load_price()
    jp = pd.read_csv(MACRO / 'jp_yields.csv', index_col=0, parse_dates=True)
    rates = {'US2Y': load_series('DGS2'), 'US3M': load_series('DGS3MO'),
             'JP2Y': jp['JP2Y'].dropna(), 'JP1Y': jp['JP1Y'].dropna()}
    # value on row d = last print dated <= d (every use below is lagged to t-1)
    for k, s in rates.items():
        px[k] = s.reindex(px.index, method='ffill')
    px['spread'] = px['US2Y'] - px['JP2Y']
    tr = px['High'] - px['Low']
    px['atr'] = tr.rolling(ATR_N).mean()
    return px.dropna(subset=['spread', 'US3M', 'JP1Y'])


# --- signals (value on row t uses rows <= t-1) --------------------------------
def z_signal(px, w):
    x, y = px['spread'], np.log(px['Close'])
    var_x = x.rolling(w).var()
    var_x = var_x.where(var_x > 1e-8)
    cov = x.rolling(w).cov(y)
    beta = cov / var_x
    resid = (y - y.rolling(w).mean()) - beta * (x - x.rolling(w).mean())
    var_res = (y.rolling(w).var() - cov ** 2 / var_x).where(lambda v: v > 1e-10)
    return (resid / np.sqrt(var_res)).shift(1)


def b_signal(px, k):
    ds = px['spread'] - px['spread'].shift(k)
    ret = px['Close'] / px['Close'].shift(k) - 1.0
    ds = ds.where(ds.abs() > 1e-9, 0.0)
    agree = np.sign(ds) == np.sign(ret)
    return pd.Series(np.where(agree, np.sign(ds), 0.0), index=px.index).shift(1).fillna(0.0)


# --- engine -------------------------------------------------------------------
def simulate(px, kind, params, lag=0):
    """Return (daily return Series, trades DataFrame)."""
    o, h, l, c = (px[k].to_numpy() for k in ('Open', 'High', 'Low', 'Close'))
    atr = px['atr'].shift(1 + lag).to_numpy()
    diff = (px['US3M'] - px['JP1Y']).shift(1).to_numpy()
    dates = px.index
    nights = np.append(np.diff(dates.values).astype('timedelta64[D]').astype(int), 1)
    if kind == 'A':
        w, entry_z, max_hold, sl_k = params
        sig = z_signal(px, w).shift(lag).to_numpy()
    else:
        sig = b_signal(px, params).shift(lag).fillna(0.0).to_numpy()

    daily = np.zeros(len(px))
    trades = []
    pos = 0
    entry = stop = 0.0
    held = 0
    t_ret = 0.0
    t_in = None
    armed = True

    def close_trade(i, reason):
        trades.append({'entry_date': t_in, 'exit_date': dates[i], 'side': side_in,
                       'entry': entry, 'ret': t_ret, 'bars': held, 'reason': reason})

    side_in = 0
    for i in range(1, len(px)):
        s = sig[i]
        # 1) exits at the open
        if pos != 0:
            reason = None
            if kind == 'A':
                if not np.isnan(s) and pos * s >= 0:
                    reason = 'z0'
                elif held >= max_hold:
                    reason = 'time'
                    armed = False
                if reason is None and pos * (o[i] - stop) <= 0:
                    reason = 'sl_gap'
                    armed = False
            elif s != pos:
                reason = 'disagree'
            if reason:
                # overnight move already booked: close(i-1) == open(i)
                close_trade(i, reason)
                pos = 0
        # 2) entries at the open
        if pos == 0:
            want = 0
            if kind == 'A':
                if not np.isnan(s):
                    if abs(s) < entry_z:
                        armed = True
                    elif armed and abs(s) > entry_z and not np.isnan(atr[i]):
                        want = -int(np.sign(s))
            else:
                want = int(s)
            if want:
                pos = side_in = want
                entry = o[i]
                t_in = dates[i]
                held = 0
                cost = SPREAD_JPY / entry
                t_ret = -cost
                daily[i] -= cost
                if kind == 'A':
                    stop = entry - pos * sl_k * atr[i]
        if pos == 0:
            continue
        # 3) mark the day: intraday stop, else carry to next open
        if kind == 'A' and (l[i] <= stop if pos > 0 else h[i] >= stop):
            fill = min(o[i], stop) if pos > 0 else max(o[i], stop)
            r = pos * (fill - o[i]) / entry
            daily[i] += r
            t_ret += r
            held += 1
            close_trade(i, 'sl')
            pos = 0
            armed = False
            continue
        swap = (pos * diff[i] - SWAP_MARKUP) / 100.0 / 365.0 * nights[i]
        r = pos * (c[i] - o[i]) / entry + swap
        daily[i] += r
        t_ret += r
        held += 1
    if pos != 0:
        close_trade(len(px) - 1, 'open_at_end')
    return pd.Series(daily, index=dates), pd.DataFrame(trades)


# --- metrics --------------------------------------------------------------------
def metrics(daily, trades, win):
    d = daily.loc[win[0]:win[1]]
    t = trades[(trades['entry_date'] >= win[0]) & (trades['entry_date'] <= win[1])]
    gp = t.loc[t['ret'] > 0, 'ret'].sum()
    gl = -t.loc[t['ret'] < 0, 'ret'].sum()
    eq = d.cumsum()
    return {'PF': gp / gl if gl > 0 else np.nan,
            'Sharpe': d.mean() / d.std() * np.sqrt(252) if d.std() > 0 else 0.0,
            'N': len(t),
            'WR': (t['ret'] > 0).mean() * 100 if len(t) else np.nan,
            'net%': d.sum() * 100,
            'maxDD%': (eq.cummax().clip(lower=0) - eq).max() * 100}


def is_pass(m):
    return bool(m['PF'] > 1.3 and m['Sharpe'] > 0.8 and m['N'] > 30)


def oos_pass(m):
    return bool(m['PF'] > 1.1 and m['Sharpe'] > 0.5)


def label(kind, p):
    return 'A W%d E%.1f H%d K%d' % ((kind,) and p) if kind == 'A' else 'B k%d' % p


# --- reconciliation / correlation ------------------------------------------------
def hourly_open(name):
    h = pd.read_csv(ROOT / 'data' / name, index_col=0, parse_dates=True)
    h.index = pd.to_datetime(h.index, utc=True, format='ISO8601').tz_localize(None)
    s = h['open'].dropna().sort_index()
    return s[~s.index.duplicated(keep='last')]


def price_recon(px):
    """Daily close (price at 00:00 UTC of d+1) vs the first hourly bar from then."""
    rows = []
    nxt = px.index.to_series().shift(-1)
    for name in ('USDJPY_1h.csv', 'USDJPY_1h_dukas.csv'):
        if not (ROOT / 'data' / name).exists():
            continue
        s = hourly_open(name)
        # only timestamps that exist at the next row's 00:00..02:00 UTC
        ref = s.reindex(pd.DatetimeIndex(nxt), method='bfill',
                        tolerance=pd.Timedelta(hours=2))
        ref.index = px.index
        for col, lab in (('Close', 'close=Open(t+1)'), ('yf_close', 'raw yf Close')):
            e = ((px[col] / ref - 1.0).abs() * 100).loc[CORR_FROM:].dropna()
            rows.append({'ref': name, 'series': lab, 'n': len(e),
                         'from': e.index.min().date(), 'to': e.index.max().date(),
                         'mean%': e.mean(), 'median%': e.median(),
                         'p95%': e.quantile(0.95), 'max%': e.max()})
    return pd.DataFrame(rows)


def existing_daily():
    """Existing strategy daily PnL (JPY): v7 grid via pullback_grid_complement, MR BT."""
    out = {}
    try:
        import pullback_grid_complement as C

        def load_data(pair):
            # same as grid_floatstop_bt.load_data, but data/*_1h.csv mixes two
            # timestamp formats, which pandas >= 2 rejects without format=
            df = pd.read_csv(ROOT / 'data' / (pair + '_1h.csv'), index_col=0)
            df.index = pd.to_datetime(df.index, utc=True, format='ISO8601')
            df = df[['open', 'high', 'low', 'close']].dropna()
            return df[~df.index.duplicated(keep='last')].sort_index()

        C.G.load_data = load_data
        g = C.build_grid_daily(C.GRID_PAIRS)
        out['grid_v7_combined'] = g['COMBINED']
    except Exception as e:
        print('[SKIP] grid correlation:', e)
    mr = Path(__file__).resolve().parent / 'mr_joint_basket_mc_merged_trades.csv'
    if mr.exists():
        t = pd.read_csv(mr, parse_dates=['exit_t'])
        day = pd.to_datetime(t['exit_t'], utc=True).dt.tz_localize(None).dt.normalize()
        out['mr_basket_bt'] = t.groupby(day)['net_jpy'].sum()
    return out


def correlations(series_by_label):
    rows = []
    for ename, e in existing_daily().items():
        for lab, d in series_by_label.items():
            lo, hi = pd.Timestamp(CORR_FROM), min(e.index.max(), d.index.max())
            cal = pd.date_range(max(lo, e.index.min()), hi, freq='B')
            # weekend PnL is rolled into the next business day
            a = e.loc[lo:hi].cumsum().reindex(cal, method='ffill').diff().iloc[1:]
            b = d.loc[lo:hi].cumsum().reindex(cal, method='ffill').diff().iloc[1:]
            aw, bw = a.resample('W').sum(), b.resample('W').sum()
            rows.append({'existing': ename, 'config': lab,
                         'from': cal[0].date(), 'to': cal[-1].date(),
                         'daily': a.corr(b), 'weekly': aw.corr(bw)})
    return pd.DataFrame(rows)


# --- report -----------------------------------------------------------------------
def md_table(df):
    lines = ['| ' + ' | '.join(df.columns) + ' |', '|' + '---|' * len(df.columns)]
    for row in df.itertuples(index=False):
        lines.append('| ' + ' | '.join(str(v) for v in row) + ' |')
    return '\n'.join(lines)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    px = load_all()
    runs = {}
    rows = []
    for kind, params in [('A', p) for p in GRID_A] + [('B', k) for k in GRID_B]:
        daily, trades = simulate(px, kind, params)
        lab = label(kind, params)
        runs[lab] = (kind, params, daily, trades)
        mi, mo = metrics(daily, trades, IS_WIN), metrics(daily, trades, OOS_WIN)
        row = {'config': lab}
        row.update({'IS_' + k: v for k, v in mi.items()})
        row.update({'OOS_' + k: v for k, v in mo.items()})
        row['IS_pass'], row['OOS_pass'] = is_pass(mi), oos_pass(mo)
        rows.append(row)
    res = pd.DataFrame(rows).sort_values('IS_Sharpe', ascending=False)
    res.round(4).to_csv(OUT / 'all_configs.csv', index=False)
    top = list(res['config'].head(5))

    lag_rows = []
    for lab in top:
        kind, params = runs[lab][:2]
        daily, trades = simulate(px, kind, params, lag=1)
        mi, mo = metrics(daily, trades, IS_WIN), metrics(daily, trades, OOS_WIN)
        lag_rows.append({'config': lab, 'IS_PF': mi['PF'], 'IS_Sharpe': mi['Sharpe'],
                         'OOS_PF': mo['PF'], 'OOS_Sharpe': mo['Sharpe']})
    lag = pd.DataFrame(lag_rows)
    lag.round(4).to_csv(OUT / 'lag1_top5.csv', index=False)

    yearly = pd.DataFrame({lab: runs[lab][2].groupby(px.index.year).sum() * 100
                           for lab in runs}).loc[2010:]
    jp = px['JP2Y'].loc['2010':]
    info = pd.DataFrame({'JP2Y_min': jp.groupby(jp.index.year).min(),
                         'JP2Y_max': jp.groupby(jp.index.year).max()})
    info.join(yearly).round(4).to_csv(OUT / 'yearly_pnl_pct.csv', index_label='year')

    pd.concat([runs[lab][3].assign(config=lab) for lab in top]).to_csv(
        OUT / 'trades_top5.csv', index=False)
    pd.DataFrame({lab: runs[lab][2] for lab in top}).to_csv(
        OUT / 'daily_ret_top5.csv', index_label='date')

    recon = price_recon(px)
    recon.round(5).to_csv(OUT / 'price_recon.csv', index=False)
    corr = correlations({lab: runs[lab][2] for lab in top})
    corr.round(4).to_csv(OUT / 'correlation.csv', index=False)

    # ---- summary.md ----
    tab = []
    for rank, lab in enumerate(top, 1):
        r = res[res['config'] == lab].iloc[0]
        lg = lag[lag['config'] == lab].iloc[0]
        for per in ('IS', 'OOS'):
            tab.append({'#': rank, 'config': lab, 'period': per,
                        'PF': '%.2f' % r[per + '_PF'],
                        'Sharpe': '%.2f' % r[per + '_Sharpe'],
                        'N': int(r[per + '_N']), 'WR%': '%.0f' % r[per + '_WR'],
                        'net%': '%.1f' % r[per + '_net%'],
                        'maxDD%': '%.1f' % r[per + '_maxDD%'],
                        'verdict': 'PASS' if r[per + '_pass'] else 'FAIL',
                        'lag1 PF/Sh': '%.2f / %.2f' % (lg[per + '_PF'], lg[per + '_Sharpe'])})
    n_is = int(res['IS_pass'].sum())
    n_oos = int(res['OOS_pass'].sum())
    n_both = int((res['IS_pass'] & res['OOS_pass']).sum())

    yt = info.join(yearly[top])
    yt = pd.DataFrame({'year': yt.index,
                       'JP2Y range': ['%.2f..%.2f' % (a, b)
                                      for a, b in zip(yt['JP2Y_min'], yt['JP2Y_max'])],
                       **{'#%d' % i: ['%+.1f' % v for v in yt[lab]]
                          for i, lab in enumerate(top, 1)}})

    md = ['# USDJPY x US-JP 2Y spread backtest',
          '',
          'Data %s .. %s. IS 2010-2019 / OOS 2020-latest. Top 5 of %d ranked by IS Sharpe. '
          'Returns are %% of notional (1x), costs included.'
          % (px.index[0].date(), px.index[-1].date(), len(res)),
          'Criteria: IS PF>1.3, Sharpe>0.8, N>30 / OOS PF>1.1, Sharpe>0.5.',
          'Pass counts over all %d configs: IS %d / OOS %d / both %d.'
          % (len(res), n_is, n_oos, n_both),
          '', '## Top 5', '', md_table(pd.DataFrame(tab)),
          '', 'B (trend confirm):', '',
          md_table(res[res['config'].str.startswith('B')][
              ['config', 'IS_PF', 'IS_Sharpe', 'IS_N', 'OOS_PF', 'OOS_Sharpe', 'OOS_N']
          ].round(2)),
          '', '## Observations', '', OBSERVATIONS,
          '', '## Yearly PnL (%)', '', md_table(yt),
          '', '## Price check since %s (abs. difference, %%)' % CORR_FROM, '',
          'data/にMT5出力CSVは無い (USDJPY_1h.csvもVPSのupdate_data.pyによるyfinance)。'
          '独立した突合先はDukascopy。', '',
          md_table(recon.round(3)),
          '', '## Correlation with existing strategies since %s' % CORR_FROM, '',
          'grid_v7 = pullback_grid_complement.build_grid_daily (旧v7の4ペアで現行v8構成ではない) / '
          'mr_basket = MR_AC+MR_CCのBTトレード (実稼働ではない)。目標 -0.2..+0.2。', '',
          md_table(corr.round(2)) if len(corr) else 'not available',
          '', '## Notes', '',
          '- yfinance JPY=XのCloseは2011年以降、当日00:00 UTCの値 (終値ではない)。終値はOpen(t+1)を使用。'
          '1/1と12/25の行は異常値のため除外。',
          '- スワップ: US3M(DGS3MO) - 日本1年、売買とも年1%を控除。AはSL/期限決済後、|z|<Eに戻るまで再エントリーしない。'
          'BはSLなし。',
          '- lag1 = 同構成をさらに1日遅らせた場合。',
          '']
    (OUT / 'summary.md').write_text('\n'.join(md), encoding='utf-8')
    print('\n'.join(md))
    print(res.head(10).round(2).to_string(index=False))


if __name__ == '__main__':
    main()
