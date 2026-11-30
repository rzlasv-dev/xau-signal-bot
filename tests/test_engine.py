"""Tes integrasi engine (risiko #22, #23, #24, #28). Data sintetis = uji mekanik, bukan kinerja strategi."""

import os
import tempfile
import unittest
from datetime import UTC, datetime

import pandas as pd

from backtest.run import SLOT_OFFSET_SECONDS, HistoricalData, run_backtest
from backtest.synthetic import generate_m5
from xaubot.config import load_settings
from xaubot.core.candles import add_atr
from xaubot.execution import lifecycle as lc
from xaubot.runner.engine import Engine

S = load_settings(apply_env=False)
M5 = add_atr(generate_m5(seed=1, days=18))


class RecordingSender:
    def __init__(self, ok=True):
        self.ok = ok
        self.messages = []

    def send(self, text):
        self.messages.append(text)
        return self.ok


def simulate(engine, data, start, end, after_cycle=None):
    t = start
    while t <= end:
        data.now = t
        interval = engine.cycle(t)
        if after_cycle:
            after_cycle(t)
        t = datetime.fromtimestamp((int(t.timestamp()) // interval + 1) * interval + SLOT_OFFSET_SECONDS, tz=UTC)


class TestEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.path = os.path.join(cls.tmp, "state.json")
        cls.data = HistoricalData(M5, S.data.atr_period)
        cls.sender = RecordingSender()
        cls.engine = Engine(S, cls.data, cls.sender, cls.path)
        cls.engine.keep_history = True
        cls.max_open_seen = 0
        cls.persisted_ok = True

        def check(_t):
            open_now = len(lc.open_signals(cls.engine.state))
            cls.max_open_seen = max(cls.max_open_seen, open_now)
            on_disk = lc.load_state(cls.path)["sent_ids"]
            cls.persisted_ok &= set(cls.engine.state["sent_ids"]) <= set(on_disk)

        start = (M5["datetime"].iloc[0] + pd.Timedelta(days=12)).to_pydatetime()
        end = M5["datetime"].iloc[-1].to_pydatetime()
        simulate(cls.engine, cls.data, start, end, check)

    def test_signals_sent_and_tracked(self):
        sigs = list(self.engine.state["signals"].values())
        self.assertGreater(len(sigs), 0, "data sintetis seharusnya menghasilkan minimal satu sinyal")
        heads = [m.split("\n")[0] for m in self.sender.messages]
        self.assertEqual(sum("STOP XAU/USD" in h for h in heads), len(self.engine.state["sent_ids"]))
        self.assertTrue(any("REKAP HARIAN" in h for h in heads))

    def test_max_open_never_exceeded(self):
        self.assertLessEqual(self.max_open_seen, S.execution.max_open_signals)

    def test_state_saved_immediately(self):
        self.assertTrue(self.persisted_ok)

    def test_every_signal_inside_session_and_rr_valid(self):
        for r in self.engine.state["signals"].values():
            conf_open = pd.Timestamp(r["conf_close"]) - pd.Timedelta(minutes=5)
            ny_hour = conf_open.tz_convert("America/New_York").hour
            self.assertTrue(2 <= ny_hour < 11, r["id"])
            risk = abs(r["entry"] - r["sl"])
            self.assertGreaterEqual(abs(r["tp1"] - r["entry"]) / risk, S.execution.min_rr_tp1 - 1e-9)
            self.assertGreaterEqual(risk, S.execution.min_sl_usd - 1e-9)


class TestEngineEdgeCases(unittest.TestCase):
    def test_failed_telegram_does_not_register(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = HistoricalData(M5, S.data.atr_period)
            sender = RecordingSender(ok=False)
            engine = Engine(S, data, sender, os.path.join(tmp, "state.json"))
            start = (M5["datetime"].iloc[0] + pd.Timedelta(days=12)).to_pydatetime()
            simulate(engine, data, start, start + pd.Timedelta(days=3))
            self.assertEqual(engine.state["sent_ids"], [])
            self.assertEqual(engine.state["signals"], {})

    def test_weekend_marks_closed_and_idles(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = HistoricalData(M5, S.data.atr_period)
            engine = Engine(S, data, RecordingSender(), os.path.join(tmp, "state.json"))
            saturday = datetime(2026, 9, 26, 12, 0, tzinfo=UTC)
            data.now = saturday
            self.assertEqual(engine.cycle(saturday), S.runtime.idle_interval_seconds)
            self.assertEqual(lc.load_state(os.path.join(tmp, "state.json"))["market_status"], "CLOSED")


class TestBacktestReport(unittest.TestCase):
    def test_backtest_uses_engine_and_reports(self):
        res = run_backtest(M5.iloc[: 288 * 15], S)
        for key in ("signals", "winrate", "net_r", "expectancy", "by_setup", "funnel", "statuses"):
            self.assertIn(key, res)
        self.assertGreater(sum(res["funnel"].values()), 0)


if __name__ == "__main__":
    unittest.main()
