"""
test_mr_ac_flags.py - daily_gate.py の MR_AC 新フラグ発火テスト
"""
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch, MagicMock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'optimizer'))

import daily_gate as dg
import mr_ac_weekly_report as _mr_rep  # キャッシュに乗せてから patch する

JST = timezone(timedelta(hours=9))

STAGE_CFG = {
    'A': {'lot': 0.1, 'hard_stop_dd_pct': 0.10},
    'B': {'lot': 0.2, 'hard_stop_dd_pct': 0.20},
    'C': {'lot': 0.3, 'hard_stop_dd_pct': 0.28},
}


def _make_report(n=35, pf=1.5, net=50000, avg=1500, last8w=10000,
                 peak_dd=0, demo_ratio=0.8, n_weeks=8):
    weekly = [{'week': f'2026-W{40+i}', 'pnl': last8w / max(n_weeks, 1), 'n': 4}
              for i in range(n_weeks)]
    return {
        'n_live_clusters': n,
        'live_pf': pf,
        'live_wr': 0.6,
        'live_net_jpy': net,
        'live_avg_per_trade': avg,
        'last_week_pnl_jpy': last8w / max(n_weeks, 1),
        'last_8w_pnl_jpy': last8w,
        'peak_dd_jpy': peak_dd,
        'peak_pnl_jpy': net,
        'demo_ratio': demo_ratio,
        'demo_avg_per_trade': avg / demo_ratio if demo_ratio else 0,
        'demo_avg_scaled': 200.0,
        'weekly_detail': weekly,
        'signals': [],
        'generated_jst': '2026-12-03 23:00 JST',
        'live_broker': 'oanda_live',
        'live_lot_scale': 0.1,
        'n_demo_clusters': 44,
    }


class TestMrAcFlags(unittest.TestCase):

    def _run_stage(self, r, stage='A', state=None, state_found=True, balance=600000.0):
        flags = []
        if state is None:
            state = {}
        with (patch.object(dg, 'load_mr_stage_cfg', return_value=STAGE_CFG),
              patch.object(dg, 'load_mr_state_stage', return_value=(stage, state, state_found)),
              patch.object(dg, '_get_live_balance', return_value=balance),
              patch.object(_mr_rep, 'build_report', return_value=r)):
            dg.check_mr_ac_stage(flags)
        return flags

    def _types(self, flags):
        return [f['type'] for f in flags]

    # ── state file 不在 ──────────────────────────────────────────────────
    def test_state_missing(self):
        flags = self._run_stage(_make_report(n=5), state_found=False)
        self.assertIn('mr_ac_state_missing', self._types(flags))

    def test_state_found_no_missing_flag(self):
        flags = self._run_stage(_make_report(n=5, peak_dd=0),
                                state={'peak_equity_stage': 500000})
        self.assertNotIn('mr_ac_state_missing', self._types(flags))

    # ── DD 接近 / 到達 ───────────────────────────────────────────────────
    def test_dd_warn_a(self):
        # 42k / 500k = 8.4% >= 10%*80%=8%
        flags = self._run_stage(_make_report(peak_dd=42000),
                                state={'peak_equity_stage': 500000})
        self.assertIn('mr_ac_dd_warn', self._types(flags))
        self.assertNotIn('mr_ac_hard_stop', self._types(flags))

    def test_dd_hard_stop_a(self):
        # 55k / 500k = 11% >= 10%
        flags = self._run_stage(_make_report(peak_dd=55000),
                                state={'peak_equity_stage': 500000})
        self.assertIn('mr_ac_hard_stop', self._types(flags))

    def test_dd_ok(self):
        flags = self._run_stage(_make_report(peak_dd=10000),
                                state={'peak_equity_stage': 500000})
        self.assertNotIn('mr_ac_dd_warn', self._types(flags))
        self.assertNotIn('mr_ac_hard_stop', self._types(flags))

    def test_dd_skipped_when_state_missing(self):
        # state_found=False → DD 評価スキップ
        flags = self._run_stage(_make_report(peak_dd=100000), state={}, state_found=False)
        self.assertNotIn('mr_ac_hard_stop', self._types(flags))
        self.assertNotIn('mr_ac_dd_warn', self._types(flags))

    # ── PF < 1.0 ────────────────────────────────────────────────────────
    def test_pf_low_at_n30(self):
        flags = self._run_stage(_make_report(n=30, pf=0.95),
                                state={'peak_equity_stage': 500000})
        self.assertIn('mr_ac_pf_low', self._types(flags))

    def test_pf_low_no_fire_before_n30(self):
        flags = self._run_stage(_make_report(n=29, pf=0.90),
                                state={'peak_equity_stage': 500000})
        self.assertNotIn('mr_ac_pf_low', self._types(flags))

    def test_pf_ok(self):
        flags = self._run_stage(_make_report(n=35, pf=1.3),
                                state={'peak_equity_stage': 500000})
        self.assertNotIn('mr_ac_pf_low', self._types(flags))

    # ── demo ratio < 50% ────────────────────────────────────────────────
    def test_demo_ratio_low(self):
        flags = self._run_stage(_make_report(n=35, demo_ratio=0.3),
                                state={'peak_equity_stage': 500000})
        self.assertIn('mr_ac_demo_ratio', self._types(flags))

    def test_demo_ratio_ok(self):
        flags = self._run_stage(_make_report(n=35, demo_ratio=0.6),
                                state={'peak_equity_stage': 500000})
        self.assertNotIn('mr_ac_demo_ratio', self._types(flags))

    # ── 8週損益 < 0 ─────────────────────────────────────────────────────
    def test_8w_pnl_negative(self):
        flags = self._run_stage(_make_report(n_weeks=8, last8w=-5000),
                                state={'peak_equity_stage': 500000})
        self.assertIn('mr_ac_8w_pnl', self._types(flags))

    def test_8w_pnl_less_than_8_no_fire(self):
        flags = self._run_stage(_make_report(n_weeks=7, last8w=-5000),
                                state={'peak_equity_stage': 500000})
        self.assertNotIn('mr_ac_8w_pnl', self._types(flags))

    def test_8w_pnl_positive_no_fire(self):
        flags = self._run_stage(_make_report(n_weeks=8, last8w=3000),
                                state={'peak_equity_stage': 500000})
        self.assertNotIn('mr_ac_8w_pnl', self._types(flags))

    # ── 昇格 A→B ────────────────────────────────────────────────────────
    def test_promote_a_to_b(self):
        # 5週 / n=22 / PF=1.3 / demo=72% / DD=5% → 全条件クリア
        r = _make_report(n=22, pf=1.3, demo_ratio=0.72, peak_dd=25000, n_weeks=5)
        flags = self._run_stage(r, state={'peak_equity_stage': 500000})
        self.assertIn('mr_ac_promote_ready', self._types(flags))
        detail = next(f['detail'] for f in flags if f['type'] == 'mr_ac_promote_ready')
        self.assertIn('A→B', detail)

    def test_promote_a_not_ready_weeks(self):
        # 3週 < 4週
        r = _make_report(n=22, pf=1.3, demo_ratio=0.72, peak_dd=25000, n_weeks=3)
        flags = self._run_stage(r, state={'peak_equity_stage': 500000})
        self.assertNotIn('mr_ac_promote_ready', self._types(flags))

    def test_promote_a_not_ready_pf(self):
        r = _make_report(n=22, pf=1.1, demo_ratio=0.72, peak_dd=25000, n_weeks=5)
        flags = self._run_stage(r, state={'peak_equity_stage': 500000})
        self.assertNotIn('mr_ac_promote_ready', self._types(flags))

    def test_promote_a_not_ready_dd(self):
        # DD 35k / 500k = 7% > 6%
        r = _make_report(n=22, pf=1.3, demo_ratio=0.72, peak_dd=35000, n_weeks=5)
        flags = self._run_stage(r, state={'peak_equity_stage': 500000})
        self.assertNotIn('mr_ac_promote_ready', self._types(flags))

    def test_promote_a_not_ready_demo(self):
        # demo ratio = 0.65 < 0.70
        r = _make_report(n=22, pf=1.3, demo_ratio=0.65, peak_dd=25000, n_weeks=5)
        flags = self._run_stage(r, state={'peak_equity_stage': 500000})
        self.assertNotIn('mr_ac_promote_ready', self._types(flags))

    def test_promote_b_to_c(self):
        # 13週 / net=43000 / DD=8% / 残高600k → 全条件クリア
        r = _make_report(n=50, pf=1.4, net=43000, peak_dd=96000, n_weeks=13)
        flags = self._run_stage(r, stage='B',
                                state={'peak_equity_stage': 800000}, balance=600000.0)
        self.assertIn('mr_ac_promote_ready', self._types(flags))
        detail = next(f['detail'] for f in flags if f['type'] == 'mr_ac_promote_ready')
        self.assertIn('B→C', detail)

    # ── Grid 新規エントリー逸脱 ─────────────────────────────────────────
    def test_grid_live_new_entry_fires(self):
        import pandas as pd
        after = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
        before = datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc)
        df = pd.DataFrame([
            {'live': True,  'magic': 20260034, 'symbol': 'AUDCAD',
             'open_time': after,  'type': 'sell', 'lots': 0.15},
            {'live': True,  'magic': 20260034, 'symbol': 'AUDCAD',
             'open_time': before, 'type': 'buy',  'lots': 0.15},
            {'live': False, 'magic': 20260034, 'symbol': 'AUDCAD',
             'open_time': after,  'type': 'sell', 'lots': 0.15},  # demo は除外
        ])
        df['open_time'] = pd.to_datetime(df['open_time'], utc=True)
        flags = []
        dg.check_grid_live_new_entries(df, flags)
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0]['type'], 'grid_live_new_entry')

    def test_grid_live_new_entry_no_fire_before_cutoff(self):
        import pandas as pd
        before = datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc)
        df = pd.DataFrame([{
            'live': True, 'magic': 20260034, 'symbol': 'AUDCAD',
            'open_time': before, 'type': 'sell', 'lots': 0.15,
        }])
        df['open_time'] = pd.to_datetime(df['open_time'], utc=True)
        flags = []
        dg.check_grid_live_new_entries(df, flags)
        self.assertEqual(flags, [])

    def test_grid_live_new_entry_no_fire_non_grid_magic(self):
        import pandas as pd
        after = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
        # MR_AC magic はチェック対象外
        df = pd.DataFrame([{
            'live': True, 'magic': 20260050, 'symbol': 'AUDCAD',
            'open_time': after, 'type': 'buy', 'lots': 0.1,
        }])
        df['open_time'] = pd.to_datetime(df['open_time'], utc=True)
        flags = []
        dg.check_grid_live_new_entries(df, flags)
        self.assertEqual(flags, [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
