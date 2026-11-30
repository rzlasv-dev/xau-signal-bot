import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pandas as pd

from xaubot.config import load_settings
from xaubot.execution import lifecycle as lc
from xaubot.execution.trade_sim import CostModel, step_trade
from xaubot.notify.telegram import TelegramSender, truncate_html

S = load_settings(apply_env=False)
COST = CostModel(spread=0.25, slippage=0.05)
T = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)  # Selasa 09:00 NY


def trade(direction="BULLISH", **kw):
    t = {
        "direction": direction,
        "entry": 2610.0,
        "sl": 2605.0,
        "tp1": 2620.0,
        "tp2": 2630.0,
        "status": "PENDING",
        "pnl_r": 0.0,
    }
    if direction == "BEARISH":
        t.update(entry=2610.0, sl=2615.0, tp1=2600.0, tp2=2590.0)
    t.update(kw)
    return t


def record(**kw):
    r = {
        "id": "SIG1",
        "origin_key": "BULL_1",
        "direction": "BULLISH",
        "entry": 2610.0,
        "sl": 2605.0,
        "tp1": 2620.0,
        "tp2": 2630.0,
        "grade": "A",
        "score": 65,
        "counter_4h": False,
        "zone_low": 2608.0,
        "zone_high": 2612.0,
        "created_at": (T - timedelta(minutes=15)).isoformat(),
        "sent_at": T.isoformat(),
        "trading_day": "2026-12-01",
        "status": "PENDING",
        "pnl_r": 0.0,
        "last_bar_ts": None,
        "refine_sent": False,
        "closed_at": None,
    }
    r.update(kw)
    return r


def bars_df(rows, start=T, minutes=5):
    return pd.DataFrame(
        [
            {
                "datetime": pd.Timestamp(start + timedelta(minutes=minutes * i)),
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
            }
            for i, (o, h, lo, c) in enumerate(rows)
        ]
    )


class TestTradeSim(unittest.TestCase):
    def test_fill_and_sl_same_bar_is_loss(self):
        t = trade()
        self.assertEqual(step_trade(t, 2604.0, 2612.0, "b1", COST), ["ENTRY_FILLED", "SL_HIT"])
        self.assertLess(t["pnl_r"], -1.0)  # slippage

    def test_buy_fill_needs_ask(self):
        t = trade()
        self.assertEqual(step_trade(t, 2609.8, 2612.0, "b1", COST), [])  # ASK 2610.05 > entry
        self.assertEqual(step_trade(t, 2609.7, 2612.0, "b2", COST), ["ENTRY_FILLED"])

    def test_no_tp_on_fill_bar_then_tp1_and_breakeven(self):
        t = trade()
        step_trade(t, 2609.0, 2621.0, "b1", COST)
        self.assertEqual(t["status"], "FILLED")
        self.assertEqual(step_trade(t, 2615.0, 2621.0, "b2", COST), ["TP1_HIT"])
        self.assertEqual(step_trade(t, 2609.9, 2618.0, "b3", COST), ["CLOSED_BE"])
        self.assertAlmostEqual(t["pnl_r"], 1.0)  # 0.5 * 2R

    def test_sell_sl_at_ask(self):
        t = trade("BEARISH")
        step_trade(t, 2608.0, 2610.5, "b1", COST)
        self.assertEqual(t["status"], "FILLED")
        self.assertEqual(step_trade(t, 2609.0, 2614.8, "b2", COST), ["SL_HIT"])  # ASK 2615.05

    def test_frontrun_cancel(self):
        t = trade()
        self.assertEqual(step_trade(t, 2611.0, 2620.5, "b1", COST), ["CANCELLED_FRONTRUN"])


class TestLifecycle(unittest.TestCase):
    def _state(self, **kw):
        st = lc.default_state()
        st["signals"]["SIG1"] = record(**kw)
        return st

    def test_phantom_fill_before_sent_ignored(self):
        st = self._state()
        # Bar 13:50–13:55 tutup sebelum sinyal dikirim (14:00) dan menyentuh entry -> diabaikan
        df = bars_df([(2612, 2613, 2609, 2611)], start=T - timedelta(minutes=10))
        lc.evaluate_signals(st, df, None, 5, T + timedelta(minutes=1), S)
        self.assertEqual(st["signals"]["SIG1"]["status"], "PENDING")

    def test_live_bar_reevaluated_until_closed(self):
        st = self._state()
        df = bars_df([(2612, 2613, 2611, 2612)])
        live = pd.Series(
            {
                "datetime": pd.Timestamp(T + timedelta(minutes=5)),
                "open": 2612.0,
                "high": 2612.5,
                "low": 2609.5,
                "close": 2610.0,
            }
        )
        evs = lc.evaluate_signals(st, df, live, 5, T + timedelta(minutes=7), S)
        self.assertEqual([e["event"] for e in evs], ["ENTRY_FILLED"])
        self.assertEqual(st["signals"]["SIG1"]["last_bar_ts"], df["datetime"].iloc[0].isoformat())
        # Siklus berikutnya: bar yang sama sudah tutup -> tidak ada event ganda
        df2 = pd.concat([df, live.to_frame().T], ignore_index=True)
        evs2 = lc.evaluate_signals(st, df2, None, 5, T + timedelta(minutes=11), S)
        self.assertEqual(evs2, [])

    def test_expiry_by_ttl_and_rollover(self):
        st = self._state()
        evs = lc.evaluate_signals(st, bars_df([]).iloc[:0], None, 5, T + timedelta(minutes=241), S)
        self.assertEqual([e["event"] for e in evs], ["EXPIRED"])
        st2 = self._state()
        rollover = datetime(2026, 12, 1, 22, 5, tzinfo=UTC)  # 17:05 NY -> hari trading baru
        rec = st2["signals"]["SIG1"]
        rec["sent_at"] = (rollover - timedelta(minutes=30)).isoformat()
        self.assertIn("rollover", lc.expiry_reason(rec, rollover, S))

    def test_bias_flip_cancels_except_counter_trend(self):
        st = self._state()
        evs = lc.evaluate_signals(st, bars_df([]).iloc[:0], None, 5, T + timedelta(minutes=5), S, bias_4h="BEARISH")
        self.assertEqual([e["event"] for e in evs], ["CANCELLED_BIAS_FLIP"])
        st2 = self._state(counter_4h=True)
        evs2 = lc.evaluate_signals(st2, bars_df([]).iloc[:0], None, 5, T + timedelta(minutes=5), S, bias_4h="BEARISH")
        self.assertEqual(evs2, [])

    def test_funnel_keeps_ok_and_ignores_stale_overwrite(self):
        st = lc.default_state()
        lc.record_funnel(st, T, {"A": "no_shift", "B": "ok"})
        lc.record_funnel(st, T, {"A": "stale", "B": "stale", "C": "stale"})
        lc.record_funnel(st, T, {"A": "invalidated"})
        self.assertEqual(st["funnel"]["2026-12-01"], {"A": "invalidated", "B": "ok", "C": "stale"})

    def test_state_roundtrip_atomic(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "state.json")
            st = self._state()
            lc.save_state(st, path)
            self.assertEqual(lc.load_state(path)["signals"]["SIG1"]["entry"], 2610.0)
            with open(path, "w") as fh:
                fh.write("{rusak")
            self.assertEqual(lc.load_state(path)["signals"], {})

    def test_daily_stats(self):
        st = lc.default_state()
        st["journal"]["2026-12-01"] = {
            "a": {"status": "TP2_HIT", "pnl_r": 2.5, "grade": "A"},
            "b": {"status": "SL_HIT", "pnl_r": -1.02, "grade": "B"},
            "c": {"status": "EXPIRED", "pnl_r": 0.0, "grade": "B"},
        }
        stats = lc.daily_stats(st, "2026-12-01")
        self.assertEqual((stats["total"], stats["tp2"], stats["sl"], stats["unfilled"]), (3, 1, 1, 1))
        self.assertEqual(stats["winrate"], 50.0)
        self.assertAlmostEqual(stats["net_r"], 1.48)


class TestTelegram(unittest.TestCase):
    def test_truncate_closes_tags(self):
        text = "<b>" + "x" * 5000 + "</b>"
        out = truncate_html(text, 300)
        self.assertLessEqual(len(out), 300)
        self.assertTrue(out.endswith("</b>"))

    def test_truncate_does_not_cut_entities(self):
        out = truncate_html("a" * 245 + "&amp;" + "b" * 100, 300)
        self.assertNotIn("&am\n", out)

    def test_fallback_plain_text_on_400(self):
        session = MagicMock()
        session.post.side_effect = [MagicMock(status_code=400, text="can't parse"), MagicMock(status_code=200)]
        sender = TelegramSender("tok", "chat", session=session)
        self.assertTrue(sender.send("<b>halo"))
        self.assertNotIn("parse_mode", session.post.call_args_list[1].kwargs["json"])

    def test_missing_credentials(self):
        self.assertFalse(TelegramSender("", "", session=MagicMock()).send("x"))


if __name__ == "__main__":
    unittest.main()
