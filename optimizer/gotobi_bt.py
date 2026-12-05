"""
gotobi_bt.py - USDJPY gotobi (5/10/15/20/25 + month-end) Tokyo-fix anomaly backtest.

G1: buy at T_in -> exit 09:55 JST.   G2: sell at 09:55 -> exit T_out.
G3: best IS G1 + best IS G2 on the same day.
Control: identical rules on all other Japanese business days.

Bars are BID, labelled by open time. A trade enters/exits at the OPEN of the first
bar at or after the target time (skipped if more than 10 minutes late).
Only exit besides time: 30 pip insurance SL measured from the entry bar price.
Cost: (spread 0.5 + slippage 0.2) pips per side = 1.4 pips per round trip.

Datasets:
  broker : data/USDJPY_M5_{oanda,axiory}.csv (MT5 server time, vps/export_rates.py)
  dukas  : data/USDJPY_5m_dukas.csv (UTC, supplementary long history)

Usage: python optimizer/gotobi_bt.py
Output: optimizer/results/gotobi/{summary.md, details.md, all_configs.csv}
        (findings.md, hand-written, is embedded into summary.md)
"""
import calendar
import sys
from datetime import date, timedelta
from pathlib import Path

import jpholiday
import numpy as np
import pandas as pd
from scipy import stats

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / 'data'
OUT = HERE / 'results' / 'gotobi'

PIP = 0.01
SL_PIPS = 30.0
SPREAD, SLIP = 0.5, 0.2
COST_BASE = 2 * (SPREAD + SLIP)       # per round trip
COST_LIGHT = SPREAD + 2 * SLIP        # sensitivity: spread paid once
FIX = '09:55'
G1_IN = ('07:00', '08:00', '08:30', '09:00')
G2_OUT = ('10:30', '11:00', '12:00')
TOL = pd.Timedelta(minutes=10)
CORR_FROM = '2024-04-01'
WD = ['月', '火', '水', '木', '金']


# ---------------------------------------------------------------- time conversion
def server_to_jst(idx):
    """MT5 server time (GMT+2 winter / GMT+3 summer, US DST) -> naive JST.

    Server midnight is the 17:00 New York close, i.e. server = New York + 7h all year.
    US (not EU) DST was confirmed against Dukascopy UTC bars (see test_gotobi_time.py).
    The only ambiguous/nonexistent hours fall on Sunday, when the market is closed.
    """
    ny = pd.DatetimeIndex(idx) - pd.Timedelta(hours=7)
    aware = ny.tz_localize('America/New_York', ambiguous=np.zeros(len(ny), bool),
                           nonexistent='shift_forward')
    return aware.tz_convert('Asia/Tokyo').tz_localize(None)


def utc_to_jst(idx):
    return pd.DatetimeIndex(idx) + pd.Timedelta(hours=9)


# ---------------------------------------------------------------- calendar
def is_biz(d):
    return d.weekday() < 5 and not jpholiday.is_holiday(d)


def in_year_end(d):
    return (d.month == 12 and d.day >= 30) or (d.month == 1 and d.day <= 3)


def prev_biz(d):
    while not is_biz(d):
        d -= timedelta(days=1)
    return d


def gotobi_days(start, end):
    """{trade date: is_month_end}. Dates landing in 12/30-1/3 are dropped."""
    out = {}
    y, m = start.year, start.month
    while date(y, m, 1) <= end + timedelta(days=31):
        month_end = prev_biz(date(y, m, calendar.monthrange(y, m)[1]))
        for nominal in (5, 10, 15, 20, 25):
            d = prev_biz(date(y, m, nominal))
            out.setdefault(d, False)
        out[month_end] = True
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return {d: me for d, me in out.items() if start <= d <= end and not in_year_end(d)}


# ---------------------------------------------------------------- data / engine
def load(name):
    if name == 'dukas':
        df = pd.read_csv(DATA / 'USDJPY_5m_dukas.csv', parse_dates=['datetime'])
        df.index = utc_to_jst(df['datetime'])
        df['spread'] = np.nan
    else:
        df = pd.read_csv(DATA / f'USDJPY_M5_{name}.csv', parse_dates=['time'])
        df.index = server_to_jst(df['time'])
    df = df[['open', 'high', 'low', 'close', 'spread']].sort_index()
    return df[~df.index.duplicated()]


class Engine:
    def __init__(self, bars):
        self.t = bars.index
        self.o, self.h, self.l = (bars[c].to_numpy() for c in ('open', 'high', 'low'))
        self.spread = bars['spread'].to_numpy() / 10.0     # points -> pips
        first, last = self.t[0].date() + timedelta(days=1), self.t[-1].date()
        self.goto = gotobi_days(first, last)
        self.days = [d.date() for d in pd.date_range(first, last)
                     if is_biz(d.date()) and not in_year_end(d.date())]

    def bar_at(self, day, hm):
        target = pd.Timestamp(f'{day} {hm}')
        i = self.t.searchsorted(target)
        if i >= len(self.t) or self.t[i] - target > TOL:
            return None
        return i

    def leg(self, t_in, t_out, side):
        """One row per business day. gross/SL in pips; spr = measured spread cost."""
        rows = {}
        for d in self.days:
            i, j = self.bar_at(d, t_in), self.bar_at(d, t_out)
            if i is None or j is None or j <= i:
                continue
            entry = self.o[i]
            stop = entry - side * SL_PIPS * PIP
            exit_px, hit = self.o[j], False
            for k in range(i, j + 1):
                # bid bars: a short is stopped on the ask
                adverse = self.l[k] if side > 0 else self.h[k] + SPREAD * PIP
                if k == j:
                    adverse = self.o[k]
                if side * (adverse - stop) <= 0:
                    gapped = side * (self.o[k] - stop) < 0
                    exit_px, hit = (self.o[k] if gapped else stop), True
                    break
            # a long pays the spread at entry, a short pays it at exit
            spr = self.spread[i] if side > 0 else self.spread[j]
            rows[d] = (side * (exit_px - entry) / PIP, hit, spr)
        return pd.DataFrame.from_dict(rows, orient='index', columns=['gross', 'sl', 'spr'])

    def config(self, parts, cost='base'):
        """parts = [(t_in, t_out, side), ...] executed on the same day and summed."""
        frames = []
        for p in parts:
            f = self.leg(*p)
            c = {'base': COST_BASE, 'light': COST_LIGHT}.get(cost)
            f['pnl'] = f['gross'] - (c if c is not None else f['spr'] + 2 * SLIP)
            frames.append(f[['pnl', 'sl']])
        out = frames[0]
        for f in frames[1:]:
            j = out.join(f, how='inner', rsuffix='_2')
            out = pd.DataFrame({'pnl': j['pnl'] + j['pnl_2'], 'sl': j['sl'] | j['sl_2']})
        out['gotobi'] = [d in self.goto for d in out.index]
        out['month_end'] = [self.goto.get(d, False) for d in out.index]
        return out


# ---------------------------------------------------------------- metrics
def metrics(pnl, years):
    x = np.asarray(pnl, float)
    if len(x) < 2:
        return dict(n=len(x), pf=np.nan, sharpe=np.nan, win=np.nan, total=0.0, dd=0.0, mean=np.nan)
    gain, loss = x[x > 0].sum(), -x[x < 0].sum()
    eq = np.concatenate([[0.0], np.cumsum(x)])
    return dict(n=len(x), pf=gain / loss if loss > 0 else np.inf,
                sharpe=x.mean() / x.std(ddof=1) * np.sqrt(len(x) / years),
                win=(x > 0).mean() * 100, total=x.sum(),
                dd=(np.maximum.accumulate(eq) - eq).max(), mean=x.mean())


def welch(df):
    a, b = df.loc[df['gotobi'], 'pnl'], df.loc[~df['gotobi'], 'pnl']
    return a.mean() - b.mean(), stats.ttest_ind(a, b, equal_var=False).pvalue


def span_years(days):
    return ((days[-1] - days[0]).days + 1) / 365.25


def evaluate(eng, label, parts):
    split = eng.days[int(len(eng.days) * 0.6)]
    periods = {'is': [d for d in eng.days if d < split], 'oos': [d for d in eng.days if d >= split]}
    df = eng.config(parts)
    res = dict(label=label, parts=parts)
    for key, days in periods.items():
        sub = df[(df.index >= days[0]) & (df.index <= days[-1])]
        for k, v in metrics(sub.loc[sub['gotobi'], 'pnl'], span_years(days)).items():
            res[f'{key}_{k}'] = v
        res[f'{key}_ctl_mean'] = sub.loc[~sub['gotobi'], 'pnl'].mean()
        res[f'{key}_ctl_pf'] = metrics(sub.loc[~sub['gotobi'], 'pnl'], span_years(days))['pf']
        res[f'{key}_p'] = welch(sub)[1]
    res['diff'], res['p'] = welch(df)
    res['is_ok'] = res['is_pf'] > 1.3 and res['is_sharpe'] > 0.8 and res['is_n'] > 30
    res['oos_ok'] = res['oos_pf'] > 1.1 and res['oos_sharpe'] > 0.5
    res['t_ok'] = res['p'] < 0.05 and res['diff'] > 0
    res['passed'] = res['is_ok'] and res['oos_ok'] and res['t_ok']
    res['sl_rate'] = df.loc[df['gotobi'], 'sl'].mean() * 100
    for cost in ('light', 'measured'):
        alt = eng.config(parts, cost)
        for key, days in periods.items():
            s = alt[(alt.index >= days[0]) & (alt.index <= days[-1]) & alt['gotobi']]['pnl']
            m = metrics(s.dropna(), span_years(days))
            res[f'{key}_pf_{cost}'] = m['pf'] if s.notna().any() else np.nan
    return res, split


def run_dataset(name):
    eng = Engine(load(name))
    results, split = [], None
    specs = [(f'G1 {t}->{FIX}', [(t, FIX, 1)]) for t in G1_IN]
    specs += [(f'G2 {FIX}->{t}', [(FIX, t, -1)]) for t in G2_OUT]
    for label, parts in specs:
        r, split = evaluate(eng, label, parts)
        results.append(r)
    # G3 components are chosen on IS only
    g1 = max(results[:len(G1_IN)], key=lambda r: r['is_sharpe'])
    g2 = max(results[len(G1_IN):], key=lambda r: r['is_sharpe'])
    g3, _ = evaluate(eng, f"G3 {g1['parts'][0][0]}->{FIX}->{g2['parts'][0][1]}",
                     g1['parts'] + g2['parts'])
    results.append(g3)
    return eng, results, split, [g1, g2, g3]


# ---------------------------------------------------------------- correlation
def correlations(best):
    """Daily PnL correlation (2024-04 onward) vs Grid and MR_AC, Dukascopy prices."""
    sys.path.insert(0, str(HERE))
    import audcad_stress_test as A
    import grid_floatstop_bt as G
    import pullback_grid_complement as P

    def load_mixed(pair):       # data/*_1h.csv mixes tz-aware and naive stamps
        df = pd.read_csv(Path(G.DATA_DIR) / f'{pair}_1h.csv', index_col=0)
        df.index = pd.to_datetime(df.index, utc=True, format='mixed')
        df = df[['open', 'high', 'low', 'close']].sort_index().dropna()
        return df[~df.index.duplicated()]

    G.load_data = load_mixed
    grid = P.build_grid_daily(P.GRID_PAIRS)['COMBINED']
    mr = A.gen_trades('AUDCAD', '4h')[0]
    mr_day = pd.to_datetime(mr['exit_t'], utc=True).dt.tz_convert(None).dt.normalize()
    mr_daily = mr.groupby(mr_day.to_numpy())['net_pips'].sum()

    eng = Engine(load('dukas'))
    end = min(grid.index.max(), mr_daily.index.max(), pd.Timestamp(eng.days[-1]))
    cal = pd.DatetimeIndex([d for d in eng.days if pd.Timestamp(CORR_FROM) <= pd.Timestamp(d) <= end])

    def align(s):
        # weekend-stamped events roll forward to the next business day
        pos = cal.searchsorted(s.index)
        keep = (s.index >= cal[0]) & (pos < len(cal))
        return s[keep].groupby(cal[pos[keep]]).sum().reindex(cal).fillna(0.0)

    others = {'Grid(4ペア旧config)': align(grid), 'MR_AC': align(mr_daily)}
    rows = []
    for r in best:
        t = eng.config(r['parts'])
        s = t.loc[t['gotobi'], 'pnl']
        s.index = pd.to_datetime(s.index)
        g = align(s)
        row = {'config': r['label']}
        for k, o in others.items():
            row[f'{k} 日次'] = g.corr(o)
            row[f'{k} 週次'] = g.resample('W').sum().corr(o.resample('W').sum())
        rows.append(row)
    return pd.DataFrame(rows), cal[0].date(), cal[-1].date()


# ---------------------------------------------------------------- report
def table(header, rows):
    lines = ['| ' + ' | '.join(header) + ' |', '|' + '---|' * len(header)]
    lines += ['| ' + ' | '.join(str(c) for c in row) + ' |' for row in rows]
    return '\n'.join(lines) + '\n'


def top_table(results):
    rows = []
    for r in sorted(results, key=lambda r: -r['is_sharpe'])[:5]:
        for key, name, ok in (('is', 'IS', r['is_ok']), ('oos', 'OOS', r['oos_ok'])):
            rows.append([r['label'], name, f"{r[key + '_pf']:.2f}", f"{r[key + '_sharpe']:.2f}",
                         r[key + '_n'], f"{r[key + '_win']:.0f}%", f"{r[key + '_total']:+.0f}",
                         f"{r[key + '_dd']:.0f}", 'OK' if ok else 'NG',
                         '**合格**' if r['passed'] else '不合格'])
    return table(['構成', '期間', 'PF', 'Sharpe', 'N', '勝率', '損益pips', '最大DDpips',
                  '期間基準', '総合'], rows)


def p_table(results):
    rows = []
    for r in sorted(results, key=lambda r: -r['is_sharpe'])[:5]:
        cost = '-' if np.isnan(r['oos_pf_measured']) else \
            f"{r['is_pf_measured']:.2f} / {r['oos_pf_measured']:.2f}"
        rows.append([r['label'], f"{r['diff']:+.2f}", f"{r['p']:.3f}", f"{r['is_p']:.3f}",
                     f"{r['oos_p']:.3f}", f"{r['is_ctl_pf']:.2f} / {r['oos_ctl_pf']:.2f}",
                     f"{r['is_pf_light']:.2f} / {r['oos_pf_light']:.2f}", cost,
                     f"{r['sl_rate']:.0f}%"])
    return table(['構成', '五十日-非五十日 pips', 'p(全期間)', 'p(IS)', 'p(OOS)', '対照群PF IS/OOS',
                  'PF 往復0.9pip IS/OOS', 'PF 実測spread IS/OOS', 'SL到達率'], rows)


def yearly_table(eng, best):
    frames = [eng.config(r['parts']) for r in best]
    years = sorted({d.year for d in eng.days})
    rows = []
    for y in years:
        row = [y]
        for f in frames:
            s = f[[d.year == y for d in f.index]]
            a, b = s.loc[s['gotobi'], 'pnl'], s.loc[~s['gotobi'], 'pnl']
            row.append(f'{a.mean():+.1f} / {b.mean():+.1f} ({len(a)})')
        rows.append(row)
    return table(['年'] + [f"{r['label']} 五十日/非 (N)" for r in best], rows)


def breakdown_table(eng, best):
    frames = [eng.config(r['parts']) for r in best]
    cuts = [(w, lambda f, i=i: f['gotobi'] & np.array([d.weekday() == i for d in f.index]))
            for i, w in enumerate(WD)]
    cuts += [('月末', lambda f: f['gotobi'] & f['month_end']),
             ('月末以外の五十日', lambda f: f['gotobi'] & ~f['month_end'])]
    rows = []
    for name, mask in cuts:
        row = [name]
        for f in frames:
            s = f.loc[mask(f), 'pnl']
            m = metrics(s, 1.0)
            row.append(f"{m['mean']:+.1f} / {m['pf']:.2f} ({m['n']})")
        rows.append(row)
    return table(['区分'] + [f"{r['label']} 平均pips/PF (N)" for r in best], rows)


def p_short_table(results):
    return table(['構成', '五十日-非五十日 pips', 'p(全期間)', 'p(IS)', 'p(OOS)'],
                 [[r['label'], f"{r['diff']:+.2f}", f"{r['p']:.3f}", f"{r['is_p']:.3f}",
                   f"{r['oos_p']:.3f}"] for r in sorted(results, key=lambda r: -r['is_sharpe'])[:5]])


def spread_0700_check():
    """Re-cost the long-sample 07:00 long with the brokers' measured 07:00 bar spread
    (median, split by US DST season) instead of the assumed 0.5 pips."""
    def is_dst(d):
        return pd.Timestamp(d).tz_localize('America/New_York').dst().total_seconds() > 0

    du = Engine(load('dukas'))
    f = du.leg('07:00', FIX, 1)
    split = du.days[int(len(du.days) * 0.6)]
    rows = []
    for name in ('oanda', 'axiory'):
        e = Engine(load(name))
        seen = {True: [], False: []}
        for d in e.days:
            i = e.bar_at(d, '07:00')
            if i is not None:
                seen[is_dst(d)].append(e.spread[i])
        med = {k: float(np.median(v)) for k, v in seen.items()}
        pnl = f['gross'] - np.array([med[is_dst(d)] for d in f.index]) - 2 * SLIP
        row = [name, f'{med[True]:.1f} / {med[False]:.1f}']
        for days in ([d for d in du.days if d < split], [d for d in du.days if d >= split]):
            x = pnl[[d in du.goto and days[0] <= d <= days[-1] for d in f.index]]
            m = metrics(x, span_years(days))
            row.append(f"{m['pf']:.2f} / {m['mean']:+.1f}")
        rows.append(row)
    return table(['実測元', '07:00 spread中央値pips 夏/冬', 'IS PF/平均pips', 'OOS PF/平均pips'], rows)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    broker = {}
    for name in ('oanda', 'axiory'):
        d = load(name)
        broker[name] = (d.index[0], d.index[-1], len(d))
    chosen = min(broker, key=lambda k: broker[k][0])      # longer history
    other = [k for k in broker if k != chosen][0]

    md = ['# USDJPY 五十日 仲値アノマリー BT\n']
    findings = OUT / 'findings.md'
    if findings.exists():
        md += ['## 所見\n', findings.read_text()]

    md.append('## データ・前提\n')
    for name, (a, b, n) in broker.items():
        md.append(f'- {name}: M5 {n:,}本, 開始 **{a:%Y-%m-%d %H:%M}** 〜 {b:%Y-%m-%d %H:%M} JST'
                  f'{" (採用: 開始が早い方。差は10分)" if name == chosen else ""}')
    md += ['- 両社とも端末の maxbars=100,000 で頭打ち(端末設定は変更していない)。約16か月しかないため、'
           'ローカルにあった Dukascopy BID 5分足(2015-07〜2026-06)を参考Bとして追加。',
           '- サーバー時刻はUS夏時間のGMT+2/+3。両社とも全週でDukascopy(UTC)と時差ゼロで一致(test_gotobi_time.py)。',
           f'- コスト往復{COST_BASE:.1f}pips(片道 spread{SPREAD}+slip{SLIP})。保険SL {SL_PIPS:.0f}pips。'
           'Sharpeは1取引リターンの年率換算。G3は2取引分のコストで、構成はISのみで選択。',
           '- 順位はIS Sharpe順(全8構成の上位5)。総合合格 = IS基準 + OOS基準 + 全期間Welch p<0.05。',
           '- G2は docs/lot_plan_2026-12.md の「1B」(仲値後ショート)と重なる。曜日別・月末内訳、コスト感度、'
           f'{other}照合は [details.md](details.md)。\n']

    det = ['# 詳細\n']
    all_rows, bests = [], {}
    for title, name in ((f'A. {chosen}実データ(指定)', chosen), ('B. Dukascopy長期(参考)', 'dukas'),
                        (f'C. {other}(照合)', other)):
        eng, results, split, best = run_dataset(name)
        bests[name] = best
        for r in results:
            all_rows.append(dict(dataset=name, split=split,
                                 **{k: v for k, v in r.items() if k != 'parts'}))
        n_go = sum(1 for d in eng.days if d in eng.goto)
        head = (f'期間 {eng.days[0]} 〜 {eng.days[-1]} / 分割日(OOS開始) **{split}** / '
                f'営業日{len(eng.days)}(うち五十日{n_go}) / 合格 {sum(r["passed"] for r in results)}/8\n')
        det += [f'\n## {title}\n', head, p_table(results),
                '\n### 曜日別・月末内訳(五十日のみ, 全期間)\n', breakdown_table(eng, best)]
        if name == other:
            det.append(table(['構成', 'IS PF', 'OOS PF', 'p', '総合'],
                             [[r['label'], f"{r['is_pf']:.2f}", f"{r['oos_pf']:.2f}", f"{r['p']:.3f}",
                               '合格' if r['passed'] else '不合格'] for r in results]))
            continue
        md += [f'\n## {title}\n', head, top_table(results), '\n### t検定(Welch)\n',
               p_short_table(results), '\n### 年別平均 pips(コスト後)\n', yearly_table(eng, best)]

    md += ['\n## 07:00起点の実測スプレッド確認(G1 07:00, Dukascopy長期)\n',
           'MT5バーのspread欄を使用(実約定のスプレッドを保証する値ではない)。\n', spread_0700_check()]

    labels = {r['label'] for r in bests[chosen]}
    pick = bests[chosen] + [r for r in bests['dukas'] if r['label'] not in labels]
    corr, a, b = correlations(pick)
    md += ['\n## 既存戦略との日次PnL相関(目標 -0.2〜+0.2)\n',
           f'期間 {a} 〜 {b}, Dukascopy価格, 取引の無い日は0。Gridは pullback_grid_complement.py の'
           '構成(GBPJPY/CHFJPY/NZDJPY/AUDCAD。現行LIVE4本とは異なる)、MR_ACはBT再構築。\n',
           table(list(corr.columns),
                 [[row[0]] + [f'{v:+.3f}' for v in row[1:]] for row in corr.itertuples(index=False)])]

    pd.DataFrame(all_rows).to_csv(OUT / 'all_configs.csv', index=False)
    (OUT / 'summary.md').write_text('\n'.join(md))
    (OUT / 'details.md').write_text('\n'.join(det))
    print('\n'.join(md))


if __name__ == '__main__':
    main()
