"""Konteks HTF untuk satu siklus scan: bias 4H/1H, dealing range 1H, kolam likuiditas, PD array HTF."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from xaubot.config import Settings
from xaubot.data.indicators import resample_hourly, resample_trading_blocks, split_closed_live
from xaubot.market.clock import ensure_utc
from xaubot.market.liquidity import Pool, equal_level_pools, session_pools, swing_pools
from xaubot.market.structure import (
    NEUTRAL,
    DealingRange,
    PDArray,
    StructureResult,
    analyze_structure,
    dealing_range,
    unmitigated_fvgs,
)


@dataclass
class MarketContext:
    now: datetime
    atr15: float
    last_close: float
    bias_4h: str = NEUTRAL
    bias_1h: str = NEUTRAL
    dr_1h: DealingRange | None = None
    pools: list[Pool] = field(default_factory=list)
    pd_arrays: list[PDArray] = field(default_factory=list)
    structure_15m: StructureResult = field(default_factory=StructureResult)

    def pools_on(self, side: str) -> list[Pool]:
        return [p for p in self.pools if p.side == side]


def _complete_only(df: pd.DataFrame, minutes: int, now: datetime) -> pd.DataFrame:
    closed, _ = split_closed_live(df, minutes, now)
    return closed


def build_context(
    closed15: pd.DataFrame,
    settings: Settings,
    now: datetime,
    df4h: pd.DataFrame | None = None,
    df1d: pd.DataFrame | None = None,
) -> MarketContext:
    """
    `closed15` = candle 15M yang SUDAH tutup (dengan kolom atr). df4h/df1d opsional dari API;
    bila tidak ada, diresample dari 15M berbasis hari trading 17:00 NY.
    """
    now = ensure_utc(now)
    st = settings.structure
    period = settings.data.atr_period

    s15 = analyze_structure(closed15, st.swing_left, st.swing_right, st.min_leg_atr, st.bos_buffer_atr)
    ctx = MarketContext(
        now=now,
        atr15=float(closed15["atr"].iloc[-1]),
        last_close=float(closed15["close"].iloc[-1]),
        structure_15m=s15,
    )

    h1 = _complete_only(resample_hourly(closed15, period), 60, now)
    h4_src = df4h if df4h is not None and len(df4h) else resample_trading_blocks(closed15, 4, period)
    h4 = _complete_only(h4_src, 240, now)
    d1 = df1d if df1d is not None and len(df1d) else resample_trading_blocks(closed15, 24, period)

    s1h = analyze_structure(h1, st.swing_left, st.swing_right, st.min_leg_atr, st.bos_buffer_atr)
    s4h = analyze_structure(h4, st.swing_left, st.swing_right, st.min_leg_atr, st.bos_buffer_atr)
    ctx.bias_1h = s1h.trend
    ctx.bias_4h = s4h.trend
    h1_recent = h1.iloc[-72:].reset_index(drop=True)
    if len(h1_recent) >= 10:
        s1h_recent = analyze_structure(h1_recent, st.swing_left, st.swing_right, st.min_leg_atr, st.bos_buffer_atr)
        ctx.dr_1h = dealing_range(h1_recent, s1h_recent)

    ctx.pools = (
        session_pools(closed15, d1, now) + equal_level_pools(h1, s1h, st.eq_tolerance_atr) + swing_pools(closed15, s15)
    )
    ctx.pd_arrays = unmitigated_fvgs(h4, "4H", lookback=30) + unmitigated_fvgs(h1, "1H", lookback=40)
    return ctx
