"""
test_daily_gate_running.py - daily_gate.py の「稼働中戦略」対応(2026-12-12)の回帰テスト

  - LIVE: MR_AC / SHK_UJ / 停止前Gridの決済は unexpected_trade にしない、それ以外は出す
  - SHK_UJ: lot 不一致 / 実現DD 80%接近 / 80,000円到達
  - heartbeat: sync 時刻基準で判定(cloud の現在時刻と比べない)/ 欠落 / sync 停止
  - 集計窓: sync 時刻から24h、日曜 sync は72h
"""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'optimizer'))

import daily_gate as dg

JST = timezone(timedelta(hours=9))


def _df(rows):
    """rows: (close_time_utc, broker, magic, symbol, lots, profit, comment)"""
    recs = []
    for i, (ct, broker, magic, sym, lots, profit, comment) in enumerate(rows):
        recs.append({'ticket': i, 'open_time': pd.Timestamp(ct) - pd.Timedelta(hours=1),
                     'close_time': pd.Timestamp(ct), 'type': 'buy', 'lots': lots,
                     'symbol': sym, 'profit': profit, 'magic': magic, 'comment': comment,
                     'broker': broker})
    cols = ['ticket', 'open_time', 'close_time', 'type', 'lots', 'symbol', 'profit',
            'magic', 'comment', 'broker']
    df = pd.DataFrame(recs, columns=cols)
    df['close_time'] = pd.to_datetime(df['close_time'])
    df['date_jst'] = df['close_time'].dt.tz_localize('UTC').dt.tz_convert(JST).dt.date
    df['live'] = df['broker'] == dg.LIVE_BROKER
    return df


START = datetime(2026, 12, 10, 19, 50, tzinfo=JST)   # 窓開始(JST) = 12-10 10:50 UTC


class TestLiveTrades(unittest.TestCase):

    def _types(self, rows):
        flags = []
        with patch.object(dg, 'load_shock_constants', return_value=(0.2, 80000.0)):
            dg.check_live(_df(rows), START, flags)
        return [f['type'] for f in flags]

    def test_mr_ac_live_is_expected(self):
        self.assertEqual(self._types([('2026-12-11 07:51', 'oanda_live', 20260050, 'AUDCAD', 0.02, 1200, 'MR_AC_MA')]), [])

    def test_shk_live_expected_and_lot_check(self):
        self.assertEqual(self._types([('2026-12-11 07:51', 'oanda_live', 20260060, 'USDJPY', 0.2, -3000, 'SHK_UJ')]), [])
        self.assertEqual(self._types([('2026-12-11 07:51', 'oanda_live', 20260060, 'USDJPY', 1.0, -3000, 'SHK_UJ')]),
                         ['live_lot_mismatch'])

    def test_grid_drain_close_is_expected(self):
        self.assertEqual(self._types([('2026-12-11 07:51', 'oanda_live', 20260034, 'AUDCAD', 0.15, 500, 'GRID_AUC')]), [])

    def test_demo_only_magic_on_live_is_unexpected(self):
        for magic, sym in ((20260052, 'GBPNZD'), (20260070, 'USDJPY'), (0, 'EURUSD')):
            self.assertEqual(self._types([('2026-12-11 07:51', 'oanda_live', magic, sym, 0.1, 10, '')]),
                             ['unexpected_trade'])

    def test_outside_window_ignored(self):
        self.assertEqual(self._types([('2026-12-10 10:00', 'oanda_live', 0, 'EURUSD', 0.1, 10, '')]), [])

    def test_demo_ignored(self):
        self.assertEqual(self._types([('2026-12-11 07:51', 'axiory', 0, 'EURUSD', 0.1, 10, '')]), [])


class TestShkDD(unittest.TestCase):

    def _run(self, profits):
        rows = [(f'2026-12-{11 + i:02d} 01:00', 'oanda_live', 20260060, 'USDJPY', 0.2, p, 'SHK_UJ')
                for i, p in enumerate(profits)]
        flags = []
        with (patch.object(dg, 'load_shock_constants', return_value=(0.2, 80000.0)),
              patch.object(dg, 'SHK_STATE_FILE', Path('/nonexistent/shk.json'))):
            r = dg.check_shk_live(_df(rows), flags)
        return [f['type'] for f in flags], r

    def test_no_trades(self):
        t, r = self._run([])
        self.assertEqual(t, [])
        self.assertEqual(r['n'], 0)

    def test_warn_at_80pct(self):
        t, r = self._run([20000, -30000, -40000])    # peak 20k -> -50k : DD 70k
        self.assertEqual(t, ['shk_dd_warn'])
        self.assertEqual(r['dd_now'], 70000)

    def test_hard_stop(self):
        t, _ = self._run([-50000, -30000])            # peak 0 -> -80k
        self.assertEqual(t, ['shk_hard_stop'])

    def test_recovered_dd_not_flagged(self):
        t, r = self._run([-70000, 60000])             # 現DD 10k(過去最大70k)
        self.assertEqual(t, [])
        self.assertEqual(r['dd_max'], 70000)


class TestHeartbeat(unittest.TestCase):

    def _hb(self, sync='2026-12-11 19:50:00', override=None, drop=()):
        hb = {}
        for cfg in dg.STRATEGIES.values():
            for k in cfg['hb']:
                hb[k] = '2026-12-11 19:49:00'
        hb['bb_monitor'] = sync
        for k in drop:
            hb.pop(k)
        hb.update(override or {})
        return hb

    def _run(self, hb, now):
        flags = []
        ref = dg.sync_ref_time(hb)
        out = dg.check_heartbeats(hb, ref, now, flags)
        return [f['type'] for f in flags], out, flags

    def test_morning_after_sync_is_ok(self):
        # 旧版は cloud now と比較して毎朝全件 stale になっていた
        t, out, _ = self._run(self._hb(), datetime(2026, 12, 12, 7, 30, tzinfo=JST))
        self.assertEqual(t, [])
        self.assertEqual(out['status'], 'ok')
        self.assertEqual(out['alive'], out['watched'])

    def test_live_daemon_stopped(self):
        hb = self._hb(override={'shock_monitor_USDJPY_oanda_live': '2026-12-11 12:00:00'})
        t, _, flags = self._run(hb, datetime(2026, 12, 12, 7, 30, tzinfo=JST))
        self.assertEqual(t, ['heartbeat_stale'])
        self.assertIn('[実弾]', flags[0]['detail'])

    def test_missing_key(self):
        hb = self._hb(drop=('gotobi_monitor_USDJPY_axiory',))
        t, _, _ = self._run(hb, datetime(2026, 12, 12, 7, 30, tzinfo=JST))
        self.assertEqual(t, ['heartbeat_missing'])

    def test_sync_stale(self):
        t, _, _ = self._run(self._hb(), datetime(2026, 12, 13, 7, 30, tzinfo=JST))
        self.assertEqual(t, ['sync_stale'])

    def test_no_heartbeat_file(self):
        t, out, _ = self._run({}, datetime(2026, 12, 12, 7, 30, tzinfo=JST))
        self.assertEqual(t, ['sync_stale'])
        self.assertEqual(out['status'], 'na')


class TestWindow(unittest.TestCase):

    def test_weekday_24h(self):
        ref = datetime(2026, 12, 10, 19, 50, tzinfo=JST)   # Thu
        self.assertEqual(ref - dg.window_start(ref, None), timedelta(days=1))

    def test_sunday_sync_72h(self):
        ref = datetime(2026, 12, 13, 19, 50, tzinfo=JST)   # Sun (Monday morning run)
        self.assertEqual(ref - dg.window_start(ref, None), timedelta(days=3))

    def test_override(self):
        ref = datetime(2026, 12, 10, 19, 50, tzinfo=JST)
        self.assertEqual(ref - dg.window_start(ref, 5), timedelta(days=5))


class TestStats(unittest.TestCase):

    def test_mr_legs_clustered_and_demo_is_axiory(self):
        rows = [('2026-12-11 07:51:00', 'oanda_live', 20260050, 'AUDCAD', 0.02, 1000, 'MR_AC_MA'),
                ('2026-12-11 07:51:05', 'oanda_live', 20260050, 'AUDCAD', 0.03, 1500, 'MR_AC_MA'),
                ('2026-12-11 07:52:00', 'exness', 20260051, 'CADCHFm', 0.01, 5, ''),
                ('2026-12-11 07:52:00', 'axiory', 20260051, 'CADCHF', 0.1, -800, '')]
        ref = datetime(2026, 12, 11, 19, 50, tzinfo=JST)
        st = dg.strategy_stats(_df(rows), dg.window_start(ref, None), ref)
        self.assertEqual(st['MR_AC']['live']['n_win'], 1)
        self.assertEqual(st['MR_AC']['live']['pnl_win'], 2500)
        self.assertEqual(st['MR_CC']['demo']['pnl_win'], -800)
        self.assertNotIn('live', st['MR_CC'])
        self.assertNotIn('demo', st['GRID_LIVE'])


if __name__ == '__main__':
    unittest.main(verbosity=1)
