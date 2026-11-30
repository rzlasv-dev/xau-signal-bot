"""Skor konfluensi 0–100 dan grade. Semua bobot dari [scoring] di settings."""

from __future__ import annotations

import pandas as pd

from xaubot.config import Settings
from xaubot.market.clock import Killzone
from xaubot.market.context import MarketContext
from xaubot.market.liquidity import SESSION_POOLS
from xaubot.market.structure import NEUTRAL
from xaubot.strategy.models import Candidate, Plan

GRADE_ORDER = {"A+": 3, "A": 2, "B": 1, "-": 0}


def has_order_block(closed: pd.DataFrame, c: Candidate, atr: float) -> bool:
    """Candle berlawanan terakhir sebelum displacement yang bodinya overlap FVG (toleransi 0.15 ATR)."""
    tol = 0.15 * atr
    start = max(0, c.origin_idx - 2)
    for k in range(c.c2_idx - 1, start - 1, -1):
        row = closed.iloc[k]
        opposite = row["close"] < row["open"] if c.is_buy else row["close"] > row["open"]
        if opposite:
            return max(c.fvg_bot - tol, float(row["low"])) <= min(c.fvg_top + tol, float(row["high"]))
    return False


def score_setup(
    c: Candidate, plan: Plan, ctx: MarketContext, closed: pd.DataFrame, kz: Killzone, s: Settings
) -> tuple[int, list[tuple[str, int]], bool]:
    """Mengembalikan (skor, rincian [(alasan, poin)], counter_4h)."""
    w = s.scoring
    parts: list[tuple[str, int]] = []

    counter_4h = ctx.bias_4h not in (NEUTRAL, c.direction)
    if ctx.bias_4h == c.direction:
        parts.append(("Searah struktur 4H", w.htf_4h_aligned))
    elif counter_4h:
        parts.append(("Melawan struktur 4H", w.htf_4h_counter))

    if ctx.bias_1h == c.direction:
        parts.append(("Searah bias 1H", w.bias_1h_aligned))

    if ctx.dr_1h is not None:
        pos = ctx.dr_1h.position(plan.entry)
        if (c.is_buy and pos < 0.5) or (not c.is_buy and pos > 0.5):
            parts.append(("Discount 1H" if c.is_buy else "Premium 1H", w.pd_zone_correct))

    session_swept = [n for n in c.swept if n in SESSION_POOLS]
    if session_swept:
        parts.append((f"Sweep {', '.join(session_swept)}", w.session_pool_sweep))

    if plan.ote_overlap:
        parts.append(("FVG di OTE 0.618–0.786", w.ote_overlap))
    elif plan.extreme_overlap:
        parts.append(("FVG di 0.786–0.886", w.extreme_overlap))

    if has_order_block(closed, c, ctx.atr15):
        parts.append(("Order block", w.order_block))

    if any(arr.direction == c.direction and arr.contains(plan.zone_low, plan.zone_high) for arr in ctx.pd_arrays):
        parts.append(("Di PD array HTF", w.htf_pd_array))

    if kz.silver_bullet:
        parts.append(("Silver Bullet", w.silver_bullet))

    if c.disp_range_atr >= w.strong_displacement_atr:
        parts.append(("Displacement kuat", w.strong_displacement))

    if plan.obstacle:
        parts.append((f"Halangan {plan.obstacle} sebelum TP1", w.obstacle_before_tp1))

    score = max(0, min(100, sum(p for _, p in parts)))
    return score, parts, counter_4h


def grade_for(score: int, s: Settings) -> str:
    g = s.grades
    if score >= g.a_plus:
        return "A+"
    if score >= g.a:
        return "A"
    if score >= g.b:
        return "B"
    return "-"


def meets_min_grade(grade: str, s: Settings) -> bool:
    return GRADE_ORDER[grade] >= GRADE_ORDER[s.grades.min_grade]
