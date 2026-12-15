import os
import tempfile
import unittest
from datetime import UTC, datetime
from unittest import mock

from tests.helpers import S, bars
from xaubot import engine as eng
from xaubot import state as st
from xaubot.strategy import ScanResult, Signal
from xaubot.telegram import truncate_html

NOW = datetime(2026, 12, 15, 9, 0, 20, tzinfo=UTC)  # Selasa 04:00 NY (jam sinyal)


def make_signal(minute: str) -> Signal:
    return Signal(
        id=f"XAU_BUY_20261215_{minute}", side="BUY", conf_ts=f"2026-12-15T{minute[:2]}:{minute[2:]}:00+00:00",
        entry=2700.0, sl=2697.0, tp1=2704.5, tp2=2709.0, risk=3.0, valid_until="2026-12-15T09:30:00+00:00",
        trend_note="Uptrend", trading_day="2026-12-15",
    )


class FakeData:
    def __init__(self):
        rows = [(2650, 2651, 2649, 2650.5)] * 120
        self.m5 = bars(rows, start="2026-12-15 00:00")

    def fetch(self, symbol, interval, outputsize, cache_ttl=0, min_bars=20):
        return self.m5


class FakeSender:
    def __init__(self):
        self.sent: list[str] = []

    def send(self, html_text):
        self.sent.append(html_text)
        return True


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "state.json")
        self.sender = FakeSender()
        self.engine = eng.Engine(S, FakeData(), self.sender, state_path=self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_signal_sent_once_saved_and_max_one_open(self):
        result = ScanResult(signals=[make_signal("0850"), make_signal("0855")])
        with mock.patch.object(eng, "scan", return_value=result):
            self.engine.cycle(NOW)
            self.engine.cycle(NOW)
        signal_msgs = [m for m in self.sender.sent if "BUY STOP" in m]
        self.assertEqual(len(signal_msgs), 1)
        saved = st.load(self.path)
        self.assertIn("XAU_BUY_20261215_0850", saved["signals"])
        self.assertEqual(saved["funnel"]["2026-12-15"].get("202612150855"), "max_open")

    def test_old_state_version_starts_fresh(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write('{"version": 2, "signals": {"x": {}}}')
        self.assertEqual(st.load(self.path)["signals"], {})

    def test_recap_sent_once_in_rollover(self):
        rollover = datetime(2026, 12, 15, 22, 10, tzinfo=UTC)
        self.engine.cycle(rollover)
        self.engine.cycle(rollover)
        self.assertEqual(sum("REKAP HARIAN" in m for m in self.sender.sent), 1)

    def test_pending_signal_tracked_from_send_time(self):
        sig = make_signal("0850")
        sig.sent_at = "2026-12-15T08:55:20+00:00"
        st.put(self.engine.state, sig)
        rows = [(2699, 2699.5, 2698.5, 2699.2)] * 120
        rows[107] = (2699, 2700, 2698.5, 2699.9)  # candle 08:55: ASK = 2700 + spread >= entry 2700
        m5 = bars(rows, start="2026-12-15 00:00")
        self.engine.update_signals(NOW, m5)
        self.assertEqual(st.signals(self.engine.state)[0].status, "FILLED")


class TestTelegram(unittest.TestCase):
    def test_truncate_closes_open_tags(self):
        text = "<b>" + "a" * 5000 + "</b>"
        out = truncate_html(text)
        self.assertLessEqual(len(out), 4096)
        self.assertTrue(out.endswith("</b>"))
