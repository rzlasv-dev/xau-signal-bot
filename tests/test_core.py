import os
import tempfile
import unittest
from datetime import UTC, datetime

import pandas as pd

from tests.helpers import bars
from xaubot import clock
from xaubot.candles import split_closed_live
from xaubot.config import load_settings


class TestClock(unittest.TestCase):
    def test_trading_day_switches_at_17_ny(self):
        # 15 Des 2026 = musim dingin, NY = UTC-5. 21:59 UTC = 16:59 NY, 22:00 UTC = 17:00 NY
        self.assertEqual(str(clock.trading_day(datetime(2026, 12, 15, 21, 59, tzinfo=UTC))), "2026-12-15")
        self.assertEqual(str(clock.trading_day(datetime(2026, 12, 15, 22, 0, tzinfo=UTC))), "2026-12-16")

    def test_market_closed_weekend_and_rollover(self):
        self.assertTrue(clock.is_market_closed(datetime(2026, 12, 19, 12, tzinfo=UTC)))  # Sabtu
        self.assertTrue(clock.is_market_closed(datetime(2026, 12, 18, 22, 30, tzinfo=UTC)))  # Jumat 17:30 NY
        self.assertFalse(clock.is_market_closed(datetime(2026, 12, 20, 23, 5, tzinfo=UTC)))  # Minggu 18:05 NY
        self.assertTrue(clock.is_rollover_break(datetime(2026, 12, 15, 22, 10, tzinfo=UTC)))
        self.assertEqual(clock.recap_day_due(datetime(2026, 12, 15, 22, 10, tzinfo=UTC)), "2026-12-15")
        self.assertIsNone(clock.recap_day_due(datetime(2026, 12, 15, 15, 0, tzinfo=UTC)))

    def test_session_hours(self):
        self.assertTrue(clock.in_hours(datetime(2026, 12, 15, 8, 0, tzinfo=UTC), (2, 11)))  # 03:00 NY
        self.assertFalse(clock.in_hours(datetime(2026, 12, 15, 16, 0, tzinfo=UTC), (2, 11)))  # 11:00 NY


class TestCandles(unittest.TestCase):
    def test_only_closed_candles_are_used(self):
        df = bars([(1, 2, 0.5, 1.5)] * 3, start="2026-12-15 08:00")
        closed, live = split_closed_live(df, 5, datetime(2026, 12, 15, 8, 12, tzinfo=UTC))
        self.assertEqual(len(closed), 2)
        self.assertEqual(pd.Timestamp(live["datetime"]), pd.Timestamp("2026-12-15 08:10", tz="UTC"))


class TestSettings(unittest.TestCase):
    def test_unknown_key_rejected(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "xaubot", "settings.toml"), encoding="utf-8") as fh:
            text = fh.read()
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False, encoding="utf-8") as tmp:
            tmp.write(text.replace("tp2_rr = 3.0", "tp2_rr = 3.0\ntp3_rr = 4.0"))
        try:
            with self.assertRaises(ValueError):
                load_settings(tmp.name)
        finally:
            os.remove(tmp.name)

    def test_env_spread_override_ignores_empty(self):
        os.environ["SPREAD_USD"] = ""
        try:
            self.assertEqual(load_settings().costs.spread, 0.25)
            os.environ["SPREAD_USD"] = "0.15"
            self.assertEqual(load_settings().costs.spread, 0.15)
        finally:
            del os.environ["SPREAD_USD"]
