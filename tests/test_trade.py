import unittest

from tests.helpers import bar
from xaubot.strategy import Signal
from xaubot.trade import step

SPREAD, SLIP = 0.25, 0.05


def buy() -> Signal:
    return Signal(
        id="XAU_BUY_x", side="BUY", conf_ts="2026-12-15T08:00:00+00:00", entry=2603.0, sl=2600.0, tp1=2607.5, tp2=2612.0,
        risk=3.0, valid_until="2026-12-15T08:35:00+00:00", trend_note="Uptrend", trading_day="2026-12-15",
    )


def sell() -> Signal:
    return Signal(
        id="XAU_SELL_x", side="SELL", conf_ts="2026-12-15T08:00:00+00:00", entry=2597.0, sl=2600.0, tp1=2592.5, tp2=2588.0,
        risk=3.0, valid_until="2026-12-15T08:35:00+00:00", trend_note="Downtrend", trading_day="2026-12-15",
    )


class TestTrade(unittest.TestCase):
    def test_trigger_and_sl_same_bar_is_loss(self):
        s = buy()
        self.assertEqual(step(s, bar("2026-12-15T08:05", 2601, 2603, 2599, 2601), SPREAD, SLIP), ["FILLED", "SL"])
        self.assertEqual(s.status, "SL")
        self.assertLess(s.result_r, -1.0)

    def test_tp1_then_breakeven(self):
        s = buy()
        step(s, bar("2026-12-15T08:05", 2602, 2603, 2601, 2602.9), SPREAD, SLIP)
        self.assertEqual(s.status, "FILLED")
        self.assertEqual(step(s, bar("2026-12-15T08:10", 2603, 2608, 2602.5, 2607), SPREAD, SLIP), ["TP1"])
        self.assertEqual(s.sl_now, s.fill)
        self.assertEqual(step(s, bar("2026-12-15T08:15", 2606, 2606, 2602, 2602.5), SPREAD, SLIP), ["BE"])
        self.assertGreater(s.result_r, 0)

    def test_tp1_and_tp2(self):
        s = buy()
        step(s, bar("2026-12-15T08:05", 2602, 2603, 2601, 2602.9), SPREAD, SLIP)
        self.assertEqual(step(s, bar("2026-12-15T08:10", 2603, 2613, 2602.5, 2612), SPREAD, SLIP), ["TP1", "TP2"])
        self.assertEqual(s.status, "TP2")

    def test_gap_fills_at_worse_open(self):
        s = buy()
        step(s, bar("2026-12-15T08:05", 2604, 2605, 2603.5, 2604.5), SPREAD, SLIP)
        self.assertAlmostEqual(s.fill, 2604 + SPREAD + SLIP, places=2)

    def test_expired_and_cancelled(self):
        s = buy()
        self.assertEqual(step(s, bar("2026-12-15T08:35", 2601, 2601.5, 2600.5, 2601), SPREAD, SLIP), ["EXPIRED"])
        s = buy()
        self.assertEqual(step(s, bar("2026-12-15T08:05", 2601, 2601.5, 2599.5, 2600), SPREAD, SLIP), ["CANCELLED"])

    def test_sell_sl_checked_at_ask(self):
        s = sell()
        step(s, bar("2026-12-15T08:05", 2598, 2598.5, 2596.5, 2597), SPREAD, SLIP)
        self.assertEqual(s.status, "FILLED")
        # high 2599.80 + spread 0.25 = ask 2600.05 >= SL 2600
        self.assertEqual(step(s, bar("2026-12-15T08:10", 2597, 2599.8, 2596.8, 2599), SPREAD, SLIP), ["SL"])
