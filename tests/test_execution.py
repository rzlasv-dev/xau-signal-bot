"""Risiko #17–#20, #22, #23 + Telegram."""

import os
import tempfile
import unittest
from datetime import timedelta
from unittest.mock import MagicMock

import pandas as pd

from xaubot.config import load_settings
from xaubot.execution import lifecycle as lc
from xaubot.execution.trade_sim import CostModel, step_trade
from xaubot.notify.telegram import TelegramSender, truncate_html

S = load_settings(apply_env=False)
COST = CostModel(0.25, 0.05)
CONF_CLOSE = pd.Timestamp("2026-12-01 08:00", tz="UTC")  # 03:00 NY


def trade(side="BUY", **kw):
    t = {"side": side, "entry": 2650.25, "sl": 2648.0, "tp1": 2654.0, "tp2": 2657.0, "status": "PENDING", "pnl_r": 0.0}
    if side == "SELL":
        t.update(entry=2650.0, sl=2652.25, tp1=2646.0, tp2=2643.0)
    t.update(kw)
    return t


class TestTradeSim(unittest.TestCase):
    def test_trigger_and_sl_same_bar_is_loss(self):
        t = trade()
        self.assertEqual(step_trade(t, 2649.0, 2650.5, 2647.5, "b1", COST), ["ENTRY_FILLED", "SL_HIT"])
        self.assertLess(t["pnl_r"], -1.0)

    def test_buy_stop_triggers_on_ask(self):
        t = trade()
        self.assertEqual(step_trade(t, 2649.0, 2649.9, 2648.5, "b1", COST), [])  # ASK 2650.15 < entry
        self.assertEqual(step_trade(t, 2649.5, 2650.0, 2648.5, "b2", COST), ["ENTRY_FILLED"])  # ASK 2650.25
        self.assertEqual(t["fill"], 2650.25)

    def test_gap_fill_is_worse_price(self):
        t = trade()
        step_trade(t, 2651.0, 2651.5, 2650.8, "b1", COST)  # buka di atas entry
        self.assertAlmostEqual(t["fill"], 2651.25)  # ASK open, bukan entry
        s = trade("SELL")
        step_trade(s, 2649.0, 2649.2, 2648.5, "b1", COST)
        self.assertEqual(s["fill"], 2649.0)

    def test_no_tp_on_fill_bar_then_tp1_be(self):
        t = trade()
        step_trade(t, 2649.5, 2655.0, 2649.0, "b1", COST)  # terpicu & menyentuh TP1 di candle yang sama
        self.assertEqual(t["status"], "FILLED")
        self.assertEqual(step_trade(t, 2652.0, 2654.5, 2651.0, "b2", COST), ["TP1_HIT"])
        self.assertEqual(step_trade(t, 2652.0, 2652.5, 2650.2, "b3", COST), ["CLOSED_BE"])
        self.assertAlmostEqual(t["pnl_r"], 0.5 * (2654.0 - 2650.25) / 2.25)

    def test_sell_sl_and_tp_at_ask(self):
        s = trade("SELL")
        step_trade(s, 2650.5, 2650.6, 2649.9, "b1", COST)
        self.assertEqual(step_trade(s, 2650.0, 2651.9, 2649.5, "b2", COST), [])  # ASK high 2652.15 < SL
        # ASK low = 2645.80 + 0.25 = 2646.05 > TP1 2646.00 -> belum tersentuh
        self.assertEqual(step_trade(s, 2647.0, 2647.2, 2645.8, "b3", COST), [])
        # ASK low = 2645.70 + 0.25 = 2645.95 <= TP1 -> tersentuh
        self.assertEqual(step_trade(s, 2647.0, 2647.2, 2645.7, "b4", COST), ["TP1_HIT"])

    def test_gap_through_sl_exits_at_open(self):
        t = trade()
        step_trade(t, 2650.0, 2650.5, 2649.5, "b1", COST)
        step_trade(t, 2646.0, 2646.5, 2645.5, "b2", COST)
        self.assertAlmostEqual(t["pnl_r"], (2646.0 - 0.05 - 2650.25) / 2.25)

    def test_sl_before_trigger_cancels(self):
        t = trade()
        self.assertEqual(step_trade(t, 2649.0, 2649.5, 2647.9, "b1", COST), ["CANCELLED_INVALIDATED"])


def record(**kw):
    r = {
        "id": "S1",
        "side": "BUY",
        "setup": "REJECTION",
        "pattern": "PIN",
        "zone_mid": 2645.2,
        "entry": 2650.25,
        "sl": 2648.0,
        "tp1": 2654.0,
        "tp2": 2657.0,
        "conf_close": CONF_CLOSE.isoformat(),
        "valid_until": (CONF_CLOSE + timedelta(minutes=30)).isoformat(),
        "sent_at": (CONF_CLOSE + timedelta(seconds=20)).isoformat(),
        "trading_day": "2026-12-01",
        "status": "PENDING",
        "pnl_r": 0.0,
        "last_bar_ts": None,
        "closed_at": None,
    }
    r.update(kw)
    return r


def m5(rows, start=CONF_CLOSE):
    return pd.DataFrame(
        [
            {"datetime": start + timedelta(minutes=5 * i), "open": o, "high": h, "low": lo, "close": c}
            for i, (o, h, lo, c) in enumerate(rows)
        ]
    )


QUIET = (2649.0, 2649.5, 2648.5, 2649.2)
TRIGGER = (2649.5, 2650.2, 2649.0, 2650.0)


class TestLifecycle(unittest.TestCase):
    def _state(self, **kw):
        st = lc.default_state()
        st["signals"]["S1"] = record(**kw)
        return st

    def test_validity_boundary_sixth_bar_triggers_seventh_not(self):
        st = self._state()
        lc.evaluate_signals(st, m5([QUIET] * 5 + [TRIGGER]), None, CONF_CLOSE + timedelta(minutes=30), S)
        self.assertEqual(st["signals"]["S1"]["status"], "FILLED")
        st2 = self._state()
        evs = lc.evaluate_signals(st2, m5([QUIET] * 6 + [TRIGGER]), None, CONF_CLOSE + timedelta(minutes=35), S)
        self.assertEqual(st2["signals"]["S1"]["status"], "EXPIRED")
        self.assertEqual([e["event"] for e in evs], ["EXPIRED"])

    def test_phantom_bars_before_send_ignored(self):
        st = self._state(sent_at=(CONF_CLOSE + timedelta(minutes=10, seconds=20)).isoformat())
        lc.evaluate_signals(st, m5([TRIGGER, QUIET]), None, CONF_CLOSE + timedelta(minutes=11), S)
        self.assertEqual(st["signals"]["S1"]["status"], "PENDING")

    def test_live_bar_reevaluated_without_double_events(self):
        st = self._state()
        live = pd.Series(
            {
                "datetime": CONF_CLOSE + timedelta(minutes=5),
                **dict(zip(("open", "high", "low", "close"), TRIGGER, strict=True)),
            }
        )
        evs1 = lc.evaluate_signals(st, m5([QUIET]), live, CONF_CLOSE + timedelta(minutes=7), S)
        evs2 = lc.evaluate_signals(st, m5([QUIET, TRIGGER]), None, CONF_CLOSE + timedelta(minutes=11), S)
        self.assertEqual([e["event"] for e in evs1], ["ENTRY_FILLED"])
        self.assertEqual(evs2, [])

    def test_can_send_limits(self):
        st = lc.default_state()
        sig = MagicMock()
        sig.id = "NEW"
        sig.setup.side = "BUY"
        sig.setup.zone.center = 2645.3
        self.assertEqual(lc.can_send(st, sig, S, merge_tol=0.5), "ok")
        st["signals"]["A"] = record(id="A")  # aktif, zona sama, arah sama
        self.assertEqual(lc.can_send(st, sig, S, merge_tol=0.5), "level_busy")
        st["signals"]["B"] = record(id="B", zone_mid=2700.0, side="SELL")
        self.assertEqual(lc.can_send(st, sig, S, merge_tol=0.5), "max_open")
        st["sent_ids"].append("NEW")
        self.assertEqual(lc.can_send(st, sig, S, merge_tol=0.5), "already_sent")

    def test_funnel_ok_never_overwritten(self):
        st = lc.default_state()
        now = CONF_CLOSE.to_pydatetime()
        lc.record_funnel(st, now, {"BUY_1": "ok", "BUY_2": "obstacle"})
        lc.record_funnel(st, now, {"BUY_1": "triggered", "BUY_2": "expired"})
        self.assertEqual(st["funnel"]["2026-12-01"], {"BUY_1": "ok", "BUY_2": "expired"})

    def test_state_atomic_roundtrip_and_bad_version(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "state.json")
            lc.save_state(self._state(), path)
            self.assertIn("S1", lc.load_state(path)["signals"])
            with open(path, "w") as fh:
                fh.write('{"version": 99, "signals": {"X": {}}}')
            self.assertEqual(lc.load_state(path)["signals"], {})
            self.assertEqual([f for f in os.listdir(d) if f.startswith(".state-")], [])

    def test_daily_stats(self):
        st = lc.default_state()
        st["journal"]["2026-12-01"] = {
            "a": {"status": "TP2_HIT", "pnl_r": 1.8, "setup": "PULLBACK"},
            "b": {"status": "SL_HIT", "pnl_r": -1.02, "setup": "REJECTION"},
            "c": {"status": "EXPIRED", "pnl_r": 0.0, "setup": "REJECTION"},
        }
        stats = lc.daily_stats(st, "2026-12-01")
        self.assertEqual((stats["total"], stats["filled"], stats["unfilled"], stats["winrate"]), (3, 2, 1, 50.0))


class TestTelegram(unittest.TestCase):
    def test_truncate_closes_tags(self):
        out = truncate_html("<b>" + "x" * 5000 + "</b>", 300)
        self.assertLessEqual(len(out), 300)
        self.assertTrue(out.endswith("</b>"))

    def test_plain_fallback_on_400_and_no_auto_retry_of_post(self):
        session = MagicMock()
        session.post.side_effect = [MagicMock(status_code=400, text="bad"), MagicMock(status_code=200)]
        self.assertTrue(TelegramSender("t", "c", session=session).send("<b>x"))
        self.assertNotIn("parse_mode", session.post.call_args_list[1].kwargs["json"])
        from xaubot.data.twelvedata import create_http_session

        retry = create_http_session().get_adapter("https://").max_retries
        self.assertNotIn("POST", retry.allowed_methods)


if __name__ == "__main__":
    unittest.main()
