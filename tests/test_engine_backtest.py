"""Tes integrasi: engine live (data & Telegram palsu) dan kesamaan hasil live vs backtest."""

import os
import tempfile
import unittest
from collections import Counter
from datetime import timedelta

import pandas as pd

from backtest.run import run_backtest
from backtest.synthetic import generate
from xaubot.config import load_settings
from xaubot.execution import lifecycle as lc
from xaubot.runner.engine import Engine

S = load_settings(apply_env=False)
DF15, DF5 = generate(seed=3, days=8)


class FakeData:
    def __init__(self):
        self.now = None
        self.calls = Counter()

    def fetch(self, symbol, interval, outputsize, cache_ttl=0, min_bars=20):
        self.calls[interval] += 1
        src = {"15min": DF15, "5min": DF5}.get(interval)
        if src is None:
            return None  # 4h/1day -> engine memakai resample dari 15M
        out = src[src["datetime"] < pd.Timestamp(self.now)].tail(outputsize).reset_index(drop=True)
        return out if len(out) >= min_bars else None


class FakeSender:
    def __init__(self):
        self.messages = []

    def send(self, text):
        self.messages.append(text)
        return True


class TestEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.data, cls.sender = FakeData(), FakeSender()
        cls.engine = Engine(S, cls.data, cls.sender, os.path.join(cls.tmp, "state.json"))
        t = DF15["datetime"].iloc[200].to_pydatetime()
        end = DF15["datetime"].iloc[-1].to_pydatetime()
        while t < end:
            cls.data.now = t
            t += timedelta(seconds=cls.engine.cycle(t))

    def test_signals_and_lifecycle_messages_sent(self):
        heads = [m.split("\n")[0] for m in self.sender.messages]
        self.assertTrue(any("LIMIT XAU/USD" in h for h in heads))
        self.assertTrue(any("REKAP HARIAN" in h for h in heads))
        self.assertTrue(any("PASAR XAU/USD TUTUP" in h for h in heads))
        self.assertTrue(any("PASAR XAU/USD BUKA" in h for h in heads))

    def test_one_signal_per_origin_and_state_persisted(self):
        state = lc.load_state(os.path.join(self.tmp, "state.json"))
        origins = [r["origin_key"] for r in state["signals"].values()]
        self.assertEqual(len(origins), len(set(origins)))
        sent = [m for m in self.sender.messages if "LIMIT XAU/USD" in m.split("\n")[0]]
        self.assertEqual(len(sent), len(state["sent_ids"]))

    def test_5m_only_fetched_while_signals_open(self):
        self.assertLess(self.data.calls["5min"], self.data.calls["15min"])


class TestBacktestParity(unittest.TestCase):
    def test_backtest_runs_and_reports(self):
        res = run_backtest(DF15, DF5, S)
        for key in ("signals", "filled", "winrate", "net_r", "expectancy", "by_grade", "funnel"):
            self.assertIn(key, res)
        self.assertGreater(res["signals"], 0)
        self.assertGreater(sum(res["funnel"].values()), 0)

    def test_same_bars_same_outcome_live_vs_backtest(self):
        """Lifecycle live (5M + candle live) dan backtest (per blok 15M) harus berakhir identik."""
        t0 = pd.Timestamp("2026-12-01 14:00", tz="UTC")
        rows = [
            (2612, 2613, 2609.5, 2611),
            (2611, 2621, 2610.5, 2620),
            (2620, 2621, 2609.8, 2611),
            (2611, 2612, 2610.5, 2611),
            (2611, 2612, 2610.5, 2611),
            (2611, 2612, 2610.5, 2611),
        ]
        bars = pd.DataFrame(
            [
                {"datetime": t0 + pd.Timedelta(minutes=5 * i), "open": o, "high": h, "low": lo, "close": c}
                for i, (o, h, lo, c) in enumerate(rows)
            ]
        )
        rec = {
            "id": "P",
            "origin_key": "P",
            "direction": "BULLISH",
            "entry": 2610.0,
            "sl": 2605.0,
            "tp1": 2620.0,
            "tp2": 2630.0,
            "grade": "A",
            "counter_4h": False,
            "sent_at": (t0 - pd.Timedelta(minutes=1)).isoformat(),
            "trading_day": "2026-12-01",
            "status": "PENDING",
            "pnl_r": 0.0,
            "last_bar_ts": None,
            "closed_at": None,
        }

        live_state = lc.default_state()
        live_state["signals"]["P"] = dict(rec)
        for k in range(1, len(bars) + 1):  # siklus tiap 5 menit, bar terakhir sebagai candle live
            now = (t0 + pd.Timedelta(minutes=5 * k - 1)).to_pydatetime()
            lc.evaluate_signals(live_state, bars.iloc[: k - 1], bars.iloc[k - 1], 5, now, S)

        bt_state = lc.default_state()
        bt_state["signals"]["P"] = dict(rec)
        for start in (0, 3):  # dua blok 15M
            now = (t0 + pd.Timedelta(minutes=5 * (start + 3))).to_pydatetime()
            lc.evaluate_signals(bt_state, bars.iloc[start : start + 3], None, 5, now, S, prune_state=False)

        self.assertEqual(live_state["signals"]["P"]["status"], "CLOSED_BE")
        self.assertEqual(live_state["signals"]["P"]["status"], bt_state["signals"]["P"]["status"])
        self.assertAlmostEqual(live_state["signals"]["P"]["pnl_r"], bt_state["signals"]["P"]["pnl_r"])


if __name__ == "__main__":
    unittest.main()
