"""Risiko #5–#12, #16."""

import unittest

import pandas as pd

from tests.helpers import T0, flat, frame
from xaubot.analysis.levels import LevelSource, build_zones, daily_sources, h1_swing_sources
from xaubot.analysis.patterns import detect
from xaubot.analysis.swings import HIGH, alternating, fractal_swings
from xaubot.analysis.trend import DOWN, SIDEWAYS, UP, h1_trend
from xaubot.config import load_settings, override

S = load_settings(apply_env=False)


def zigzag(points: list[float], bars_per_leg: int = 4, start=T0, minutes: int = 60):
    """Candle mengikuti garis lurus antar titik balik; titik balik menjadi swing yang jelas."""
    rows = []
    for a, b in zip(points[:-1], points[1:], strict=True):
        for k in range(bars_per_leg):
            o = a + (b - a) * k / bars_per_leg
            c = a + (b - a) * (k + 1) / bars_per_leg
            rows.append((o, max(o, c) + 0.2, min(o, c) - 0.2, c))
    return frame(rows, start=start, minutes=minutes)


class TestSwings(unittest.TestCase):
    def test_confirmed_at_is_after_right_bars(self):
        df = frame([(1, 2, 0.5, 1.5), (1.5, 3, 1, 2.5), (2.5, 5, 2, 4), (4, 4.5, 3, 3.5), (3.5, 4, 2.5, 3)], minutes=60)
        sw = [s for s in fractal_swings(df, 2, 2, 60) if s.kind == HIGH]
        self.assertEqual(len(sw), 1)
        self.assertEqual(sw[0].idx, 2)
        self.assertEqual(sw[0].confirmed_at, T0 + pd.Timedelta(hours=5))  # close candle idx 4
        # Tanpa 2 candle kanan, swing belum ada
        self.assertEqual([s for s in fractal_swings(df.iloc[:4], 2, 2, 60) if s.kind == HIGH], [])

    def test_alternating_filters_small_swings(self):
        df = zigzag([10, 20, 19.5, 30, 15])
        seq = alternating(fractal_swings(df, 2, 2, 60), df["atr"].to_numpy(), 1.0)
        kinds = [s.kind for s in seq]
        self.assertTrue(all(a != b for a, b in zip(kinds, kinds[1:], strict=False)))


class TestTrend(unittest.TestCase):
    def test_uptrend_downtrend_and_sideways(self):
        up = h1_trend(zigzag([100, 110, 105, 115, 108, 120, 114, 118]), S.trend)
        self.assertEqual(up.direction, UP)
        self.assertLess(up.leg_low, up.leg_high)
        down = h1_trend(zigzag([120, 110, 115, 105, 112, 100, 106, 102]), S.trend)
        self.assertEqual(down.direction, DOWN)
        side = h1_trend(zigzag([100, 108, 104, 110, 102, 112, 101, 106]), S.trend)  # high naik, low turun
        self.assertEqual(side.direction, SIDEWAYS)

    def test_uptrend_broken_when_close_below_last_higher_low(self):
        broken = h1_trend(zigzag([100, 110, 105, 115, 108, 120, 114, 118, 107]), S.trend)
        self.assertNotEqual(broken.direction, UP)


class TestLevels(unittest.TestCase):
    def _h1_with_swing(self, touch: bool):
        rows = flat(30, mid=2650.0, half_range=1.0)
        rows[10] = (2650.0, 2660.0, 2649.0, 2651.0)  # swing high 2660
        if touch:
            rows[20] = (2650.0, 2660.2, 2649.0, 2651.0)  # sentuhan kedua (dalam toleransi)
        return frame(rows, minutes=60)

    def test_h1_swing_needs_second_touch_and_formed_at_is_second_touch(self):
        self.assertFalse([x for x in h1_swing_sources(self._h1_with_swing(False), S.levels) if x.price == 2660.0])
        src = [x for x in h1_swing_sources(self._h1_with_swing(True), S.levels) if x.price == 2660.0]
        self.assertEqual(len(src), 1)
        self.assertEqual(src[0].formed_at, T0 + pd.Timedelta(hours=21))  # close candle sentuhan ke-2

    def test_zone_width_capped_and_future_sources_ignored(self):
        t = T0
        srcs = [LevelSource(100.0 + 0.2 * k, "M15_SWING", t) for k in range(6)]  # 100.0 .. 101.0
        zones = build_zones(srcs, atr_h1=1.0, cfg=S.levels, as_of=t)
        self.assertTrue(all(z.high - z.low <= 0.5 + 1e-9 for z in zones))
        self.assertGreater(len(zones), 1)
        future = [LevelSource(200.0, "PDH", t + pd.Timedelta(minutes=5))]
        self.assertEqual(build_zones(future, 1.0, S.levels, as_of=t), [])

    def test_daily_levels_from_trading_day(self):
        # 30 jam H1 mulai Senin 22:00 UTC (17:00 NY) -> hari trading Selasa penuh lalu awal Rabu
        start = pd.Timestamp("2026-11-30 22:00", tz="UTC")
        rows = [(2650.0 + i, 2651.0 + i, 2649.0 + i, 2650.5 + i) for i in range(30)]
        h1 = frame(rows, start=start, minutes=60)
        now = (start + pd.Timedelta(hours=30)).to_pydatetime()  # Rabu 04:00 UTC
        kinds = {s.kind: s for s in daily_sources(h1, now)}
        self.assertEqual(kinds["PDH"].price, 2651.0 + 23)  # high hari Selasa (24 candle pertama)
        self.assertEqual(kinds["PDL"].price, 2649.0)
        self.assertEqual(kinds["DAY_OPEN"].price, 2650.0 + 24)
        self.assertEqual(kinds["PDH"].formed_at, start + pd.Timedelta(hours=24))


class TestPatterns(unittest.TestCase):
    def _with(self, *candles):
        return frame(flat(30) + list(candles))  # ATR ~2

    def test_pin_bar_including_doji(self):
        f, why = detect(self._with((2650.0, 2650.3, 2648.0, 2650.2)), 30, S.patterns)
        self.assertEqual((f.kind, f.side, why), ("PIN", "BUY", "ok"))
        doji, _ = detect(self._with((2650.0, 2650.1, 2647.8, 2650.0)), 30, S.patterns)  # body 0
        self.assertEqual((doji.kind, doji.side), ("PIN", "BUY"))

    def test_engulfing_strict_and_two_candle_extremes(self):
        df = self._with((2650.5, 2650.6, 2649.4, 2649.8), (2649.7, 2650.9, 2649.6, 2650.8))
        f, _ = detect(df, 31, S.patterns)
        self.assertEqual((f.kind, f.side, f.start_idx), ("ENGULF", "BUY", 30))
        self.assertEqual(f.low, 2649.4)  # ekstrem formasi 2 candle
        same_body = self._with((2650.5, 2650.6, 2649.4, 2649.8), (2649.8, 2650.6, 2649.6, 2650.5))
        self.assertIsNone(detect(same_body, 31, S.patterns)[0])

    def test_ambiguous_and_small_candles_rejected(self):
        amb = self._with((2650.0, 2650.3, 2649.9, 2650.2), (2650.3, 2650.35, 2649.0, 2650.0))
        self.assertEqual(detect(amb, 31, S.patterns), (None, "ambiguous"))
        small = self._with((2650.0, 2650.3, 2649.9, 2650.2))
        self.assertEqual(detect(small, 30, S.patterns), (None, "small_candle"))

    def test_min_range_configurable(self):
        loose = override(S, "patterns", min_range_atr_m5=0.01)
        self.assertNotEqual(detect(self._with((2650.0, 2650.3, 2649.9, 2650.2)), 30, loose.patterns)[1], "small_candle")


if __name__ == "__main__":
    unittest.main()
