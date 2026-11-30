"""Orkestrasi satu scan 15M: konteks HTF -> kandidat (tahap 1–3) -> rencana (tahap 4) -> skor -> setup."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from xaubot.config import Settings
from xaubot.data.indicators import split_closed_live
from xaubot.market.clock import Killzone, ensure_utc, killzone
from xaubot.market.context import MarketContext, build_context
from xaubot.strategy.candidates import find_candidates
from xaubot.strategy.models import Setup
from xaubot.strategy.planner import plan_trade
from xaubot.strategy.scoring import grade_for, meets_min_grade, score_setup

MIN_CLOSED_BARS = 100


@dataclass
class ScanResult:
    setups: list[Setup] = field(default_factory=list)
    funnel: dict[str, str] = field(default_factory=dict)  # kunci kandidat -> alasan / "ok"
    context: MarketContext | None = None
    note: str = ""


def scan(
    df15: pd.DataFrame,
    s: Settings,
    now: datetime,
    df4h: pd.DataFrame | None = None,
    df1d: pd.DataFrame | None = None,
    kz: Killzone | None = None,
) -> ScanResult:
    now = ensure_utc(now)
    kz = kz or killzone(now, s.sessions)
    closed, live = split_closed_live(df15, 15, now)
    if len(closed) < MIN_CLOSED_BARS:
        return ScanResult(note=f"Data 15M closed belum cukup ({len(closed)} bar).")

    ctx = build_context(closed, s, now, df4h=df4h, df1d=df1d)
    candidates, funnel = find_candidates(closed, ctx, s)

    best: dict[str, Setup] = {}
    last = len(closed) - 1
    for c in candidates:
        plan, reason = plan_trade(c, closed, live, ctx, s)
        if plan is None:
            funnel.setdefault(c.key, reason)
            continue
        score, parts, counter_4h = score_setup(c, plan, ctx, closed, kz, s)
        grade = grade_for(score, s)
        if not meets_min_grade(grade, s):
            funnel.setdefault(c.key, "low_score")
            continue
        funnel[c.key] = "ok"
        setup = Setup(c, plan, score, grade, parts, counter_4h, age_bars=last - c.c3_idx)
        # Satu origin (titik sweep/BOS) -> hanya setup dengan skor tertinggi; seri -> FVG paling awal
        prev = best.get(setup.origin_key)
        if prev is None or setup.score > prev.score:
            best[setup.origin_key] = setup

    setups = sorted(best.values(), key=lambda x: (x.score, -x.age_bars), reverse=True)
    note = "Setup valid ditemukan." if setups else "Belum ada setup yang lolos 4 syarat wajib + skor minimal."
    return ScanResult(setups=setups, funnel=funnel, context=ctx, note=note)
