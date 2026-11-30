import unittest

import pandas as pd

from tests.helpers import POOL_PRICE, T0, bar, bullish_sweep_scenario, context_for, mirror
from xaubot.config import load_settings, override
from xaubot.data.indicators import add_atr
from xaubot.market.clock import Killzone
from xaubot.market.liquidity import Pool, is_swept_since
from xaubot.market.structure import BEARISH, BULLISH, analyze_structure
from xaubot.strategy.candidates import find_candidates, is_displacement
from xaubot.strategy.planner import plan_trade
from xaubot.strategy.scoring import grade_for, meets_min_grade, score_setup

S = load_settings(apply_env=False)
NO_KZ = Killzone(True, "NY", "NY_X", False, "NY Killzone")


class TestStructure(unittest.TestCase):
    def test_bos_uses_only_confirmed_swings(self):
        rows = []
        prices = [10, 11, 12, 11, 10, 9, 10, 11, 12.5, 13, 14]  # swing high 12 di idx 2, ditembus idx 8
        for i, p in enumerate(prices):
            rows.append(bar(i, p - 0.2, p + 0.3, p - 0.3, p))
        df = add_atr(pd.DataFrame(rows))
        res = analyze_structure(df, 2, 2, min_leg_atr=0.5, bos_buffer_atr=0.0)
        self.assertEqual(res.trend, BULLISH)
        ev = res.events[-1]
        self.assertEqual(ev.direction, BULLISH)
        self.assertGreater(ev.idx, ev.swing_idx + 2)  # BOS terjadi setelah swing terkonfirmasi

    def test_pool_sweep_after_formation_only(self):
        df = bullish_sweep_scenario()
        pool = Pool("PDL", "SSL", POOL_PRICE, T0)
        self.assertTrue(is_swept_since(pool, df, T0))
        self.assertFalse(is_swept_since(pool, df, df["datetime"].iloc[113]))


class TestCandidates(unittest.TestCase):
    def test_displacement_rules(self):
        self.assertTrue(is_displacement(7.5, 12.5, 10, 0.7, 0.55, 1.2, 0.5, 3.2))  # body kuat
        self.assertTrue(is_displacement(6.5, 13.0, 10, 0.7, 0.55, 1.2, 0.5, 3.2))  # candle lebar
        self.assertFalse(is_displacement(3.0, 14.0, 10, 0.7, 0.55, 1.2, 0.5, 3.2))  # wick panjang
        self.assertFalse(is_displacement(30, 35, 10, 0.7, 0.55, 1.2, 0.5, 3.2))  # news spike

    def test_bullish_sweep_displacement_shift(self):
        df = bullish_sweep_scenario()
        cands, funnel = find_candidates(df, context_for(df), S)
        self.assertEqual(len(cands), 1)
        c = cands[0]
        self.assertEqual((c.direction, c.event, c.shift), (BULLISH, "SWEEP", "CISD"))
        self.assertEqual(c.swept, ("PDL",))
        self.assertEqual((c.fvg_bot, c.fvg_top, c.origin_ext), (2596.5, 2599.0, 2593.0))

    def test_pool_formed_after_origin_is_not_swept(self):
        df = bullish_sweep_scenario()
        late_pool = Pool("LONDON_LOW", "SSL", POOL_PRICE, df["datetime"].iloc[113])
        cands, _ = find_candidates(df, context_for(df, pools=[late_pool]), S)
        self.assertEqual(cands, [])

    def test_pool_already_taken_earlier_is_not_liquidity(self):
        df = bullish_sweep_scenario()
        df.loc[50, "low"] = 2594.0  # pool 2595 sudah diambil jauh sebelum sweep
        cands, _ = find_candidates(add_atr(df.drop(columns=["atr"])), context_for(df), S)
        self.assertEqual(cands, [])

    def test_small_fvg_is_counted_in_funnel(self):
        df = bullish_sweep_scenario()
        df.loc[114, "low"] = 2596.6  # gap 0.1 < 0.15 ATR
        df = add_atr(df.drop(columns=["atr"]))
        cands, funnel = find_candidates(df, context_for(df), S)
        self.assertEqual(cands, [])
        self.assertIn("fvg_too_small", funnel.values())


class TestPlanner(unittest.TestCase):
    def _plan(self, df, live=None, settings=S, ctx=None):
        ctx = ctx or context_for(df)
        cands, _ = find_candidates(df, ctx, settings)
        self.assertEqual(len(cands), 1)
        return plan_trade(cands[0], df, live, ctx, settings)

    def test_limit_plan_ote_entry_sl_targets(self):
        plan, reason = self._plan(bullish_sweep_scenario())
        self.assertEqual(reason, "ok")
        self.assertEqual(plan.entry_mode, "LIMIT")
        self.assertTrue(plan.ote_overlap)
        self.assertAlmostEqual(plan.entry, 2607.0 - 0.705 * 14.0, places=6)  # 0.705 leg 2593–2607
        self.assertLess(plan.sl, 2593.0)
        self.assertGreaterEqual(plan.rr1, S.risk.min_rr_tp1)
        self.assertEqual(plan.tp1_label, "Fib -0.272")

    def test_in_zone_uses_current_price(self):
        df = bullish_sweep_scenario()
        live = pd.Series(bar(len(df), 2600.0, 2600.5, 2596.8, 2597.0))
        plan, reason = self._plan(df, live)
        self.assertEqual(reason, "ok")
        self.assertEqual(plan.entry_mode, "IN_ZONE")
        self.assertAlmostEqual(plan.entry, 2597.0)

    def test_retest_then_run_away_is_missed(self):
        df = bullish_sweep_scenario(after_bars=3)
        extra = [
            bar(len(df), 2604.0, 2604.5, 2597.0, 2600.0),  # retest entry
            bar(len(df) + 1, 2600.0, 2606.0, 2599.5, 2605.5),
        ]  # lari > 0.8 ATR
        df = add_atr(pd.concat([df.drop(columns=["atr"]), pd.DataFrame(extra)], ignore_index=True))
        plan, reason = self._plan(df)
        self.assertIsNone(plan)
        self.assertEqual(reason, "missed")

    def test_close_below_fvg_invalidates(self):
        df = bullish_sweep_scenario(after_bars=2)
        extra = [bar(len(df), 2600.0, 2600.5, 2595.5, 2596.0)]  # close di bawah FVG bottom
        df = add_atr(pd.concat([df.drop(columns=["atr"]), pd.DataFrame(extra)], ignore_index=True))
        plan, reason = self._plan(df)
        self.assertEqual(reason, "invalidated")

    def test_stale_setup_rejected(self):
        df = bullish_sweep_scenario(after_bars=S.strategy.max_setup_age_bars + 1)
        plan, reason = self._plan(df)
        self.assertEqual(reason, "stale")

    def test_sell_mirror_adds_spread_to_sl(self):
        df = mirror(bullish_sweep_scenario())
        pools = [Pool("PDH", "BSL", 5200.0 - POOL_PRICE, T0)]
        ctx = context_for(df, pools=pools)
        cands, _ = find_candidates(df, ctx, S)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0].direction, BEARISH)
        plan, reason = plan_trade(cands[0], df, None, ctx, S)
        self.assertEqual(reason, "ok")
        expected_sl = cands[0].origin_ext + S.risk.sl_buffer_atr * ctx.atr15 + S.costs.spread
        self.assertAlmostEqual(plan.sl, expected_sl)
        self.assertLess(plan.tp1, plan.entry)


class TestScoring(unittest.TestCase):
    def test_score_breakdown_and_grade(self):
        df = bullish_sweep_scenario()
        ctx = context_for(df, bias_4h=BULLISH, bias_1h=BULLISH)
        c = find_candidates(df, ctx, S)[0][0]
        plan, _ = plan_trade(c, df, None, ctx, S)
        score, parts, counter = score_setup(c, plan, ctx, df, NO_KZ, S)
        labels = [p[0] for p in parts]
        self.assertFalse(counter)
        self.assertIn("Searah struktur 4H", labels)
        self.assertIn("Sweep PDL", labels)
        self.assertIn("FVG di OTE 0.618–0.786", labels)
        self.assertEqual(score, sum(p for _, p in parts))
        self.assertEqual(grade_for(score, S), "A+" if score >= 75 else "A" if score >= 60 else "B")

    def test_counter_4h_penalty(self):
        df = bullish_sweep_scenario()
        ctx = context_for(df, bias_4h=BEARISH)
        c = find_candidates(df, ctx, S)[0][0]
        plan, _ = plan_trade(c, df, None, ctx, S)
        score, parts, counter = score_setup(c, plan, ctx, df, NO_KZ, S)
        self.assertTrue(counter)
        self.assertIn(("Melawan struktur 4H", S.scoring.htf_4h_counter), parts)

    def test_min_grade_filter(self):
        strict = override(S, "grades", min_grade="A")
        self.assertFalse(meets_min_grade("B", strict))
        self.assertTrue(meets_min_grade("A+", strict))
        self.assertFalse(meets_min_grade("-", S))


if __name__ == "__main__":
    unittest.main()
