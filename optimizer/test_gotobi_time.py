"""
test_gotobi_time.py - Guard the server-time -> JST conversion and the gotobi calendar.

Usage: python optimizer/test_gotobi_time.py
Data checks are skipped when the (git-ignored) CSVs are absent.
"""
from datetime import date

import pandas as pd

import gotobi_bt as B


def jst(server):
    return B.server_to_jst(pd.DatetimeIndex([server]))[0]


def test_fix_bar():
    # server time of the JST 09:55 bar
    cases = [
        ('2026-07-10 03:55', '2026-07-10 09:55'),   # summer, GMT+3
        ('2026-01-09 02:55', '2026-01-09 09:55'),   # winter, GMT+2
        ('2026-03-10 03:55', '2026-03-10 09:55'),   # US DST on, EU still off
        ('2025-10-28 03:55', '2025-10-28 09:55'),   # EU DST off, US still on
        ('2025-11-04 02:55', '2025-11-04 09:55'),   # both off
        ('2026-03-06 02:55', '2026-03-06 09:55'),   # last Friday before US DST
        ('2026-03-09 03:55', '2026-03-09 09:55'),   # first Monday of US DST
    ]
    for server, want in cases:
        assert jst(server) == pd.Timestamp(want), (server, jst(server), want)
    # 07:00 JST in winter is server midnight; in summer 01:00
    assert jst('2026-01-09 00:00') == pd.Timestamp('2026-01-09 07:00')
    assert jst('2026-07-10 01:00') == pd.Timestamp('2026-07-10 07:00')


def test_calendar():
    g = B.gotobi_days(date(2025, 1, 1), date(2026, 12, 31))
    assert date(2026, 1, 5) in g                       # Monday
    assert date(2025, 1, 10) in g
    assert date(2025, 5, 2) in g and date(2025, 5, 5) not in g   # 5/5,5/3 holiday chain
    assert date(2025, 10, 3) in g                      # Sun 10/5 -> Fri
    assert date(2025, 2, 10) in g
    assert g[date(2025, 5, 30)] is True                # 5/31 is Saturday
    assert g[date(2025, 5, 23)] is False               # Sun 5/25 -> Fri 5/23
    assert not any(B.in_year_end(d) for d in g)
    assert all(B.is_biz(d) for d in g)


def test_against_dukascopy():
    """5m returns of converted broker bars must line up with Dukascopy (UTC) every week."""
    if not (B.DATA / 'USDJPY_5m_dukas.csv').exists():
        print('  [skip] no dukas data')
        return
    ref = B.load('dukas')['close'].diff()
    for name in ('oanda', 'axiory'):
        if not (B.DATA / f'USDJPY_M5_{name}.csv').exists():
            print(f'  [skip] no {name} data')
            continue
        x = B.load(name)['close'].diff()
        corr = {}
        for shift in (-1, 0, 1):
            y = x.copy()
            y.index = y.index + pd.Timedelta(hours=shift)
            j = pd.concat([y, ref], axis=1, join='inner').dropna()
            j.columns = ['a', 'b']
            corr[shift] = j.groupby(j.index.to_period('W')).apply(lambda g: g['a'].corr(g['b']))
        t = pd.DataFrame(corr).dropna()
        assert len(t) > 30, len(t)
        assert (t.idxmax(axis=1) == 0).all(), (name, t[t.idxmax(axis=1) != 0])
        assert t[0].min() > 0.8, (name, t[0].min())
        print(f'  {name}: {len(t)} weeks aligned at zero offset, min corr {t[0].min():.3f}')


if __name__ == '__main__':
    for fn in (test_fix_bar, test_calendar, test_against_dukascopy):
        fn()
        print(f'PASS {fn.__name__}')
