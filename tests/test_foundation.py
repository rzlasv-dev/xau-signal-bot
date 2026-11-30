import os
import unittest
from datetime import UTC, datetime
from unittest.mock import patch

import pandas as pd

from xaubot.config import load_settings, override
from xaubot.data.indicators import add_atr, resample_hourly, resample_trading_blocks, split_closed_live
from xaubot.market import clock


def utc(*args):
    return datetime(*args, tzinfo=UTC)


class TestConfig(unittest.TestCase):
    def test_defaults_and_env_override(self):
        s = load_settings(apply_env=False)
        self.assertEqual(s.instrument.symbol, "XAU/USD")
        self.assertEqual(s.grades.min_grade, "B")
        with patch.dict(os.environ, {"SPREAD_USD": "0.15", "MIN_GRADE": "a"}):
            s2 = load_settings()
        self.assertAlmostEqual(s2.costs.spread, 0.15)
        self.assertEqual(s2.grades.min_grade, "A")

    def test_invalid_values_rejected(self):
        with patch.dict(os.environ, {"MIN_GRADE": "C"}):
            with self.assertRaises(ValueError):
                load_settings()
        s = load_settings(apply_env=False)
        self.assertEqual(override(s, "risk", min_rr_tp1=2.0).risk.min_rr_tp1, 2.0)
        self.assertEqual(s.risk.min_rr_tp1, 1.5)  # aslinya tidak berubah (frozen)

    def test_unknown_key_rejected(self):
        import tempfile

        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as fh:
            fh.write("[risk]\nmin_rr = 2\n")
        try:
            with self.assertRaises(ValueError):
                load_settings(fh.name, apply_env=False)
        finally:
            os.remove(fh.name)


class TestClock(unittest.TestCase):
    def setUp(self):
        self.sessions = load_settings(apply_env=False).sessions

    def test_trading_day_rollover(self):
        # 30 Nov 2026 (Senin), musim dingin: NY = UTC-5
        self.assertEqual(clock.trading_day(utc(2026, 11, 30, 21, 59)).isoformat(), "2026-11-30")
        self.assertEqual(clock.trading_day(utc(2026, 11, 30, 22, 0)).isoformat(), "2026-12-01")
        self.assertEqual(clock.trading_day_start_utc(utc(2026, 11, 30, 12, 0)), utc(2026, 11, 29, 22, 0))

    def test_market_hours(self):
        self.assertTrue(clock.is_market_closed(utc(2026, 11, 27, 22, 30)))  # Jumat 17:30 NY
        self.assertTrue(clock.is_market_closed(utc(2026, 11, 29, 22, 30)))  # Minggu 17:30 NY (pre-open)
        self.assertFalse(clock.is_market_closed(utc(2026, 11, 29, 23, 0)))  # Minggu 18:00 NY
        self.assertTrue(clock.is_rollover_break(utc(2026, 12, 1, 22, 15)))  # Selasa 17:15 NY
        self.assertEqual(clock.recap_day_due(utc(2026, 12, 1, 22, 15)), "2026-12-01")
        self.assertEqual(clock.recap_day_due(utc(2026, 11, 27, 22, 15)), "2026-11-27")  # Jumat
        self.assertIsNone(clock.recap_day_due(utc(2026, 11, 29, 22, 15)))  # Minggu

    def test_minutes_until_open_for_weekend_parking(self):
        self.assertEqual(clock.minutes_until_open(utc(2026, 11, 30, 12, 0)), 0.0)  # Senin buka
        self.assertAlmostEqual(clock.minutes_until_open(utc(2026, 11, 29, 22, 5)), 55.0)  # Minggu 17:05 NY
        self.assertAlmostEqual(clock.minutes_until_open(utc(2026, 11, 27, 22, 0)), 49 * 60.0)  # Jumat 17:00 NY

    def test_killzones_dst_and_silver_bullet(self):
        london = clock.killzone(utc(2026, 11, 30, 8, 30), self.sessions)  # 03:30 NY
        self.assertTrue(london.active)
        self.assertEqual(london.name, "LONDON")
        self.assertTrue(london.silver_bullet)
        self.assertEqual(london.kz_id, "LONDON_20261130")
        ny_summer = clock.killzone(utc(2026, 7, 1, 11, 0), self.sessions)  # 07:00 NY (EDT)
        self.assertEqual(ny_summer.name, "NY")
        self.assertFalse(ny_summer.silver_bullet)
        self.assertFalse(clock.killzone(utc(2026, 11, 30, 17, 0), self.sessions).active)  # 12:00 NY

    def test_dashboard_window_wraps_midnight(self):
        self.assertTrue(clock.in_dashboard_window(utc(2026, 11, 30, 13, 0), self.sessions))  # 20:00 WIB
        self.assertTrue(clock.in_dashboard_window(utc(2026, 11, 30, 20, 0), self.sessions))  # 03:00 WIB
        self.assertFalse(clock.in_dashboard_window(utc(2026, 11, 30, 3, 0), self.sessions))  # 10:00 WIB


class TestIndicators(unittest.TestCase):
    def _df(self, n=12, start="2026-11-30 10:00"):
        ts = pd.date_range(start, periods=n, freq="15min", tz="UTC")
        return add_atr(pd.DataFrame({"datetime": ts, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5}))

    def test_split_closed_live_by_timestamp(self):
        df = self._df(4)  # 10:00, 10:15, 10:30, 10:45
        closed, live = split_closed_live(df, 15, utc(2026, 11, 30, 10, 50))
        self.assertEqual(len(closed), 3)
        self.assertEqual(live["datetime"], pd.Timestamp("2026-11-30 10:45", tz="UTC"))
        # API terlambat: bar 10:45 belum ada -> tidak ada candle live, closed tetap 3
        closed2, live2 = split_closed_live(df.iloc[:3], 15, utc(2026, 11, 30, 10, 50))
        self.assertEqual(len(closed2), 3)
        self.assertIsNone(live2)

    def test_resample_keeps_timezone(self):
        df = self._df(16, "2026-11-30 22:00")  # mulai tepat awal hari trading (17:00 NY)
        h1 = resample_hourly(df)
        self.assertEqual(len(h1), 4)
        self.assertEqual(str(h1["datetime"].dt.tz), "UTC")
        h4 = resample_trading_blocks(df, 4)
        self.assertEqual(h4["datetime"].iloc[0], pd.Timestamp("2026-11-30 22:00", tz="UTC"))


if __name__ == "__main__":
    unittest.main()
