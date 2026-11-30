"""Risiko #2, #8, #14, #15, #21 dan aturan TP/obstacle."""

import unittest
from datetime import timedelta

import pandas as pd

from tests.helpers import flat, frame
from xaubot.analysis.levels import LevelSource, Zone
from xaubot.analysis.patterns import detect
from xaubot.analysis.trend import DOWN, SIDEWAYS, UP, TrendState
from xaubot.config import load_settings
from xaubot.strategy.models import BREAKOUT_RETEST, PULLBACK, REJECTION, SetupCandidate
from xaubot.strategy.pipeline import pending_status
from xaubot.strategy.planner import plan_trade
from xaubot.strategy.setups import classify, is_breakout_retest

S = load_settings(apply_env=False)
PIN_BUY = (2646.6, 2646.9, 2645.1, 2646.8)  # pin bar bullish menyentuh support 2645.0–2645.4


def zone(lo, hi, kind="H1_SWING"):
    return Zone(lo, hi, (LevelSource(lo, kind, pd.Timestamp("2026-11-01", tz="UTC")),))


SUPPORT = zone(2645.0, 2645.4)


def m5_with_pin(prefix=None):
    rows = (prefix if prefix is not None else flat(30, mid=2647.5)) + [PIN_BUY]
    df = frame(rows)
    f, why = detect(df, len(df) - 1, S.patterns)
    assert why == "ok" and f.side == "BUY", why
    return df, f


class TestClassify(unittest.TestCase):
    def test_trend_rules(self):
        df, f = m5_with_pin()
        up_shallow = TrendState(UP, 2630.0, 2650.0)  # koreksi 24.5% -> rejection
        up_deep = TrendState(UP, 2640.0, 2660.0)  # koreksi 74.5% -> pullback
        self.assertEqual(classify(df, f, [SUPPORT], up_shallow, S.setups)[0].kind, REJECTION)
        self.assertEqual(classify(df, f, [SUPPORT], up_deep, S.setups)[0].kind, PULLBACK)
        self.assertEqual(classify(df, f, [SUPPORT], TrendState(SIDEWAYS), S.setups)[0].kind, REJECTION)
        self.assertEqual(classify(df, f, [SUPPORT], TrendState(DOWN, 2640, 2660), S.setups), (None, "against_trend"))

    def test_no_level_when_close_not_back_above_zone(self):
        df, f = m5_with_pin()
        high_zone = zone(2646.7, 2647.0)  # close 2646.8 belum di atas zona
        self.assertEqual(classify(df, f, [high_zone], TrendState(SIDEWAYS), S.setups), (None, "no_level"))

    def test_breakout_retest_order_and_failed_breakout(self):
        below = flat(15, mid=2643.0)
        breakout = [(2643.5, 2647.6, 2643.4, 2647.4)]
        hold = flat(6, mid=2647.6)
        df, f = m5_with_pin(below + breakout + hold)
        self.assertTrue(is_breakout_retest(df, f, SUPPORT, S.setups))
        self.assertEqual(classify(df, f, [SUPPORT], TrendState(UP, 2630, 2650), S.setups)[0].kind, BREAKOUT_RETEST)
        # Breakout gagal (close kembali di bawah zona) lalu breakout kedua sukses -> tetap breakout+retest
        failed = [(2647.0, 2647.2, 2643.8, 2644.0)]
        df2, f2 = m5_with_pin(below + breakout + failed + breakout + hold)
        self.assertTrue(is_breakout_retest(df2, f2, SUPPORT, S.setups))
        # Breakout gagal dan harga tetap di bawah zona -> bukan breakout+retest
        df3, f3 = m5_with_pin(below + breakout + hold + failed + flat(2, mid=2644.0))
        self.assertFalse(is_breakout_retest(df3, f3, SUPPORT, S.setups))


class TestPlanner(unittest.TestCase):
    def _setup(self):
        df, f = m5_with_pin()
        return df, SetupCandidate(REJECTION, f, SUPPORT, TrendState(SIDEWAYS), pd.Timestamp(df["datetime"].iloc[-1]))

    def test_entry_sl_and_level_targets(self):
        df, st = self._setup()
        atr = float(df["atr"].iloc[-1])
        plan, why = plan_trade(st, df, [SUPPORT, zone(2652.0, 2652.3), zone(2656.0, 2656.2)], S)
        self.assertEqual(why, "ok")
        self.assertAlmostEqual(plan.entry, 2646.9 + S.costs.spread)  # buy stop dinilai di ASK
        self.assertAlmostEqual(plan.sl, 2645.1 - S.execution.sl_buffer_atr_m5 * atr)
        self.assertEqual((plan.tp1, plan.tp2), (2652.0, 2656.0))  # tepi bawah resistance
        self.assertGreaterEqual(plan.rr1, S.execution.min_rr_tp1)
        self.assertEqual(plan.valid_until, st.conf_close + timedelta(minutes=30))

    def test_obstacle_fallback_and_straddle(self):
        df, st = self._setup()
        self.assertEqual(plan_trade(st, df, [SUPPORT, zone(2648.5, 2648.6)], S), (None, "obstacle"))  # < 1R
        self.assertEqual(plan_trade(st, df, [SUPPORT, zone(2647.0, 2647.3)], S), (None, "obstacle"))  # apit entry
        plan, _ = plan_trade(st, df, [SUPPORT, zone(2649.8, 2650.0)], S)  # 1R–1.5R
        self.assertAlmostEqual(plan.rr1, S.execution.fallback_rr_tp1)
        self.assertAlmostEqual(plan.rr2, S.execution.fallback_rr_tp2)
        plan2, _ = plan_trade(st, df, [SUPPORT], S)  # tanpa level
        self.assertEqual(plan2.tp1_label, "2R")

    def test_touched_zone_never_target(self):
        df, st = self._setup()
        plan, _ = plan_trade(st, df, [SUPPORT], S)
        self.assertGreater(plan.tp1, plan.entry)

    def test_sl_too_small_rejected(self):
        rows = flat(30, mid=2647.5, half_range=0.3) + [(2646.9, 2647.0, 2646.5, 2646.95)]
        df = frame(rows)
        f, why = detect(df, 30, S.patterns)
        self.assertEqual(why, "ok")
        st = SetupCandidate(
            REJECTION, f, zone(2646.4, 2646.5), TrendState(SIDEWAYS), pd.Timestamp(df["datetime"].iloc[-1])
        )
        self.assertEqual(plan_trade(st, df, [st.zone], S), (None, "sl_size"))  # SL < $1.50

    def test_sell_sl_includes_spread(self):
        rows = flat(30, mid=2652.5) + [(2653.4, 2654.9, 2653.1, 2653.2)]  # pin bar bearish
        df = frame(rows)
        f, why = detect(df, 30, S.patterns)
        self.assertEqual((why, f.side), ("ok", "SELL"))
        res = zone(2654.6, 2655.0)
        st = SetupCandidate(REJECTION, f, res, TrendState(SIDEWAYS), pd.Timestamp(df["datetime"].iloc[-1]))
        plan, _ = plan_trade(st, df, [res], S)
        atr = float(df["atr"].iloc[-1])
        self.assertAlmostEqual(plan.entry, 2653.1)
        self.assertAlmostEqual(plan.sl, 2654.9 + S.execution.sl_buffer_atr_m5 * atr + S.costs.spread)
        self.assertLess(plan.tp1, plan.entry)


class TestPendingStatus(unittest.TestCase):
    def setUp(self):
        df, f = m5_with_pin()
        self.st = SetupCandidate(REJECTION, f, SUPPORT, TrendState(SIDEWAYS), pd.Timestamp(df["datetime"].iloc[-1]))
        self.plan, _ = plan_trade(self.st, df, [SUPPORT], S)
        self.now = self.st.conf_close.to_pydatetime() + timedelta(minutes=1)

    def _after(self, rows):
        return frame(rows, start=self.st.conf_close)

    def test_statuses(self):
        p, spr = self.plan, S.costs.spread
        self.assertEqual(pending_status(p, True, self._after([]).iloc[:0], None, spr, self.now), "ok")
        trig = self._after([(2646.8, p.entry - spr + 0.01, 2646.5, 2646.9)])
        self.assertEqual(pending_status(p, True, trig, None, spr, self.now), "triggered")
        inval = self._after([(2646.8, 2646.85, p.sl - 0.01, 2646.0)])
        self.assertEqual(pending_status(p, True, inval, None, spr, self.now), "invalidated")
        late = (p.valid_until + pd.Timedelta(seconds=1)).to_pydatetime()
        self.assertEqual(pending_status(p, True, self._after([]).iloc[:0], None, spr, late), "expired")
        live = pd.Series(
            {"datetime": self.st.conf_close, "open": 2646.8, "high": p.entry, "low": 2646.7, "close": 2647}
        )
        self.assertEqual(pending_status(p, True, self._after([]).iloc[:0], live, spr, self.now), "triggered")


if __name__ == "__main__":
    unittest.main()
