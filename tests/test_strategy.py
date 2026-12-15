import unittest
from datetime import UTC, datetime

import pandas as pd

from backtest.run import run_backtest, synthetic_m5
from tests.helpers import S, bars
from xaubot.candles import ema
from xaubot.strategy import DOWN, NONE, UP, check_candle, h1_trend, plan, still_valid


def h1_series(step: float, n: int = 120) -> pd.DataFrame:
    rows = [(2600 + i * step, 2600 + i * step + 2, 2600 + i * step - 2, 2600 + (i + 1) * step) for i in range(n)]
    return bars(rows, start="2026-12-08 00:00", minutes=60)


def with_ema(df: pd.DataFrame) -> pd.DataFrame:
    return df.assign(ema=ema(df["close"], S.strategy.ema_pullback_m5))


class TestTrend(unittest.TestCase):
    def test_up_down_none(self):
        self.assertEqual(h1_trend(h1_series(1.0), S)[0], UP)
        self.assertEqual(h1_trend(h1_series(-1.0), S)[0], DOWN)
        self.assertEqual(h1_trend(h1_series(0.0), S)[0], NONE)

    def test_too_little_data_is_none(self):
        self.assertEqual(h1_trend(h1_series(1.0, n=30), S)[0], NONE)


class TestCandle(unittest.TestCase):
    def setUp(self):
        # Naik pelan, lalu koreksi menyentuh EMA 20, lalu candle bullish kuat
        rows = [(2600 + i * 0.5, 2601 + i * 0.5, 2599.5 + i * 0.5, 2600.5 + i * 0.5) for i in range(60)]
        self.base = rows

    def test_pullback_and_bullish_confirmation(self):
        df = with_ema(bars(self.base))
        line = float(df["ema"].iloc[-1])
        df = with_ema(bars(self.base + [(line + 1.0, line + 1.2, line - 0.3, line + 0.2), (line + 0.2, line + 2.5, line, line + 2.3)]))
        self.assertEqual(check_candle(df, len(df) - 1, "BUY", S), "ok")

    def test_no_pullback(self):
        df = with_ema(bars(self.base))
        self.assertEqual(check_candle(df, len(df) - 1, "BUY", S), "no_pullback")

    def test_bearish_candle_is_not_buy_confirmation(self):
        df = with_ema(bars(self.base))
        line = float(df["ema"].iloc[-1])
        df = with_ema(bars(self.base + [(line + 2, line + 2.2, line - 0.5, line + 0.1)]))
        self.assertEqual(check_candle(df, len(df) - 1, "BUY", S), "no_confirmation")


class TestPlan(unittest.TestCase):
    def test_buy_plan_levels_and_rr(self):
        rows = [(2600, 2602, 2598, 2601)] * 30 + [(2600, 2603, 2597, 2602.5)]
        df = with_ema(bars(rows))
        sig, reason = plan(df, len(df) - 1, "BUY", S, "Uptrend")
        self.assertEqual(reason, "ok")
        self.assertAlmostEqual(sig.entry, 2603 + S.costs.spread, places=2)
        self.assertLess(sig.sl, 2597)
        self.assertAlmostEqual((sig.tp1 - sig.entry) / sig.risk, S.execution.tp1_rr, places=1)

    def test_sell_sl_includes_spread(self):
        rows = [(2600, 2602, 2598, 2599)] * 30 + [(2600, 2601, 2595, 2595.5)]
        df = with_ema(bars(rows))
        sig, _ = plan(df, len(df) - 1, "SELL", S, "Downtrend")
        atr = float(df["atr"].iloc[-1])
        self.assertAlmostEqual(sig.sl, round(2602 + S.execution.sl_buffer_atr * atr + S.costs.spread, 2), places=2)

    def test_sl_too_small_rejected(self):
        rows = [(2600, 2600.3, 2599.7, 2600.1)] * 30
        df = with_ema(bars(rows))
        self.assertEqual(plan(df, len(df) - 1, "BUY", S, "Uptrend")[1], "sl_size")


class TestStillValid(unittest.TestCase):
    def test_statuses(self):
        rows = [(2600, 2602, 2598, 2601)] * 30 + [(2600, 2603, 2597, 2602.5)]
        df = with_ema(bars(rows))
        sig, _ = plan(df, len(df) - 1, "BUY", S, "Uptrend")
        now = datetime(2026, 12, 15, 10, 40, tzinfo=UTC)
        empty = df.iloc[0:0]
        self.assertEqual(still_valid(sig, empty, None, S.costs.spread, now), "ok")
        hit = bars([(2602, 2603.5, 2601, 2603)], start="2026-12-15 10:35")
        self.assertEqual(still_valid(sig, hit, None, S.costs.spread, now), "triggered")
        late = pd.Timestamp(sig.valid_until).to_pydatetime()
        self.assertEqual(still_valid(sig, empty, None, S.costs.spread, late), "expired")


class TestScanSmoke(unittest.TestCase):
    def test_engine_runs_on_synthetic_data(self):
        result = run_backtest(synthetic_m5(days=4), S)
        self.assertGreater(result["signals"], 0)
        self.assertGreaterEqual(result["signals"], result["filled"])
