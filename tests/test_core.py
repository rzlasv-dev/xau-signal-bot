"""Risiko #1, #3, #4 + loader settings."""

import os
import tempfile
import unittest
from datetime import UTC, datetime
from unittest.mock import patch

import pandas as pd

from tests.helpers import T0, flat, frame
from xaubot.config import load_settings, override
from xaubot.core import clock
from xaubot.core.candles import normalize_ohlc, resample, split_closed_live


def utc(*a):
    return datetime(*a, tzinfo=UTC)


class TestSettings(unittest.TestCase):
    def test_defaults_env_and_validation(self):
        s = load_settings(apply_env=False)
        self.assertEqual(s.session.signal_hours_ny, (2, 11))
        self.assertEqual(s.execution.validity_bars, 6)
        with patch.dict(os.environ, {"SPREAD_USD": "0.15"}):
            self.assertAlmostEqual(load_settings().costs.spread, 0.15)
        with patch.dict(os.environ, {"SPREAD_USD": "abc"}), self.assertRaises(ValueError):
            load_settings()
        with self.assertRaises(ValueError):
            override(s, "execution", min_sl_atr_m5=5.0)  # min >= max
        with self.assertRaises(ValueError):
            override(s, "execution", obstacle_rr=2.0)  # obstacle > min_rr

    def test_unknown_key_and_wrong_type_rejected(self):
        for content in ("[execution]\nvalidity = 6\n", "[execution]\nvalidity_bars = 6.5\n", "[foo]\nx = 1\n"):
            with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as fh:
                fh.write(content)
            try:
                with self.assertRaises(ValueError):
                    load_settings(fh.name, apply_env=False)
            finally:
                os.remove(fh.name)


class TestClock(unittest.TestCase):
    def test_trading_day_and_week(self):
        self.assertEqual(clock.trading_day(utc(2026, 12, 1, 21, 59)).isoformat(), "2026-12-01")  # 16:59 NY
        self.assertEqual(clock.trading_day(utc(2026, 12, 1, 22, 0)).isoformat(), "2026-12-02")  # 17:00 NY
        self.assertEqual(clock.trading_day_start_utc(utc(2026, 12, 1, 12)), utc(2026, 11, 30, 22))
        # Minggu malam (buka pasar) masuk minggu trading baru
        self.assertEqual(clock.trading_week_key(utc(2026, 11, 29, 23, 30)), clock.trading_week_key(utc(2026, 12, 2)))

    def test_dst_summer(self):
        self.assertEqual(clock.trading_day_start_utc(utc(2026, 7, 1, 12)), utc(2026, 6, 30, 21))  # EDT
        self.assertTrue(clock.in_hours(utc(2026, 7, 1, 6, 0), (2, 11)))  # 02:00 EDT
        self.assertFalse(clock.in_hours(utc(2026, 7, 1, 15, 0), (2, 11)))  # 11:00 EDT

    def test_market_hours_recap_and_open(self):
        self.assertTrue(clock.is_market_closed(utc(2026, 12, 4, 22, 0)))  # Jumat 17:00 NY
        self.assertTrue(clock.is_market_closed(utc(2026, 12, 6, 22, 30)))  # Minggu 17:30 NY
        self.assertFalse(clock.is_market_closed(utc(2026, 12, 6, 23, 0)))  # Minggu 18:00 NY
        self.assertTrue(clock.is_rollover_break(utc(2026, 12, 1, 22, 10)))
        self.assertEqual(clock.recap_day_due(utc(2026, 12, 1, 22, 10)), "2026-12-01")
        self.assertIsNone(clock.recap_day_due(utc(2026, 12, 6, 22, 10)))
        self.assertAlmostEqual(clock.minutes_until_open(utc(2026, 12, 6, 22, 0)), 60.0)
        self.assertEqual(clock.minutes_until_open(utc(2026, 12, 2, 12)), 0.0)


class TestCandles(unittest.TestCase):
    def test_normalize_sorts_dedupes_and_drops_invalid(self):
        raw = pd.DataFrame(
            {
                "datetime": ["2026-12-01 07:05", "2026-12-01 07:00", "2026-12-01 07:05", "2026-12-01 07:10"],
                "open": [2, 1, 3, 5],
                "high": [3, 2, 4, 4],
                "low": [1, 0.5, 2, 6],
                "close": [2.5, 1.5, 3.5, 5],
                "volume": [0, 0, 0, 0],
            }
        )
        out = normalize_ohlc(raw)
        self.assertEqual(len(out), 2)  # duplikat dibuang (ambil terakhir), candle high<low dibuang
        self.assertTrue(out["datetime"].is_monotonic_increasing)
        self.assertEqual(out["open"].iloc[1], 3.0)

    def test_split_closed_live_by_timestamp(self):
        df = frame(flat(4))  # 07:00 .. 07:15
        closed, live = split_closed_live(df, 5, utc(2026, 12, 1, 7, 17))
        self.assertEqual(len(closed), 3)
        self.assertEqual(live["datetime"], T0 + pd.Timedelta(minutes=15))
        closed2, live2 = split_closed_live(df.iloc[:3], 5, utc(2026, 12, 1, 7, 17))  # API telat
        self.assertEqual(len(closed2), 3)
        self.assertIsNone(live2)

    def test_resample_marks_incomplete_bar_as_live(self):
        h1 = resample(frame(flat(18)), 60)  # 07:00–08:25 -> H1 07:00 lengkap, 08:00 belum
        closed, live = split_closed_live(h1, 60, utc(2026, 12, 1, 8, 30))
        self.assertEqual(len(closed), 1)
        self.assertIsNotNone(live)


if __name__ == "__main__":
    unittest.main()
