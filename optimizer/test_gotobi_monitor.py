"""test_gotobi_monitor.py - calendar and schedule checks for vps/gotobi_monitor.py

Run: python optimizer/test_gotobi_monitor.py
"""
import os
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'vps'))
import gotobi_monitor as g

FAIL = []


def check(name, got, want):
    ok = (got == want)
    print(('PASS ' if ok else 'FAIL ') + name + ('' if ok else '  got=%r want=%r' % (got, want)))
    if not ok:
        FAIL.append(name)


def jst(y, m, d, hh, mm, ss=0):
    return datetime(y, m, d, hh, mm, ss, tzinfo=g.JST)


# [1] calendar
check('2026-12 gotobi', sorted(g.gotobi_days(2026, 12)),
      [date(2026, 12, 4), date(2026, 12, 10), date(2026, 12, 15), date(2026, 12, 18),
       date(2026, 12, 25), date(2026, 12, 30)])          # 5=Sat->4, 20=Sun->18, 31 off->30
check('2026-05 GW: 5th -> May 1', date(2026, 5, 1) in g.gotobi_days(2026, 5), True)
check('2026-05-05 holiday not gotobi', g.is_gotobi(date(2026, 5, 5)), False)
check('2027-01 10th (Sun) -> Jan 8', date(2027, 1, 8) in g.gotobi_days(2027, 1), True)
check('2027-01-11 holiday not gotobi', g.is_gotobi(date(2027, 1, 11)), False)
check('2026-01-05 Mon gotobi', g.is_gotobi(date(2026, 1, 5)), True)
check('2026-02 month end 28 Sat -> 27', date(2026, 2, 27) in g.gotobi_days(2026, 2), True)
check('2026-12-11 not gotobi', g.is_gotobi(date(2026, 12, 11)), False)

# [2] schedule on a gotobi day (2026-12-15 Tue)
S = g.new_day_state(date(2026, 12, 15))
check('07:59 nothing', g.decide(jst(2026, 12, 15, 7, 59, 59), S, False, False), [])
check('08:00 open long', g.decide(jst(2026, 12, 15, 8, 0, 0), S, False, False), ['open_long'])
check('08:14 retry long', g.decide(jst(2026, 12, 15, 8, 14, 59), S, False, False), ['open_long'])
check('08:15 window closed', g.decide(jst(2026, 12, 15, 8, 15, 0), S, False, False), [])
check('long already opened today', g.decide(jst(2026, 12, 15, 8, 5),
      dict(S, long_opened=True), False, False), [])
check('09:53 hold long', g.decide(jst(2026, 12, 15, 9, 53, 59), dict(S, long_opened=True), True, False), [])
check('09:54 switch', g.decide(jst(2026, 12, 15, 9, 54, 0), dict(S, long_opened=True), True, False),
      ['close_long', 'open_short'])
check('09:55:29 short still allowed', g.decide(jst(2026, 12, 15, 9, 55, 29), S, False, False), ['open_short'])
check('09:55:30 too late for short', g.decide(jst(2026, 12, 15, 9, 55, 30), S, False, False), [])
check('late long is closed', g.decide(jst(2026, 12, 15, 10, 30), S, True, False), ['close_long'])
check('10:59 hold short', g.decide(jst(2026, 12, 15, 10, 59, 59), dict(S, short_opened=True), False, True), [])
check('11:00 close short', g.decide(jst(2026, 12, 15, 11, 0), dict(S, short_opened=True), False, True), ['close_short'])
check('close-only: no entries', g.decide(jst(2026, 12, 15, 8, 0), S, False, False, close_only=True), [])
check('close-only: exits still run', g.decide(jst(2026, 12, 15, 9, 54), S, True, False, close_only=True), ['close_long'])

# [3] non-gotobi day (2026-12-11 Fri)
S2 = g.new_day_state(date(2026, 12, 11))
check('non-gotobi 08:00 nothing', g.decide(jst(2026, 12, 11, 8, 0), S2, False, False), [])
check('non-gotobi 09:54 nothing', g.decide(jst(2026, 12, 11, 9, 54), S2, False, False), [])
check('non-gotobi leftover short closed', g.decide(jst(2026, 12, 11, 11, 0), S2, False, True), ['close_short'])

print('ALL PASS' if not FAIL else '%d FAIL' % len(FAIL))
sys.exit(1 if FAIL else 0)
