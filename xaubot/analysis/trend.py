"""Trend H1 dari struktur swing HH/HL vs LH/LL (candle H1 closed). Risiko #5, #16."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from xaubot.analysis.swings import HIGH, LOW, alternating, fractal_swings
from xaubot.config import Trend

UP, DOWN, SIDEWAYS = "UP", "DOWN", "SIDEWAYS"


@dataclass(frozen=True)
class TrendState:
    direction: str
    leg_low: float | None = None  # leg H1 terakhir (untuk kedalaman pullback)
    leg_high: float | None = None
    reason: str = ""

    def allows(self, side: str) -> bool:
        """Apakah arah BUY/SELL searah trend (SIDEWAYS dianggap tidak searah)."""
        return (side == "BUY" and self.direction == UP) or (side == "SELL" and self.direction == DOWN)


def h1_trend(h1: pd.DataFrame, cfg: Trend) -> TrendState:
    """`h1` = candle H1 yang SUDAH tutup, dengan kolom atr."""
    swings = alternating(
        fractal_swings(h1, cfg.swing_left, cfg.swing_right, 60), h1["atr"].to_numpy(), cfg.min_swing_atr_h1
    )
    highs = [s for s in swings if s.kind == HIGH]
    lows = [s for s in swings if s.kind == LOW]
    if len(highs) < 2 or len(lows) < 2:
        return TrendState(SIDEWAYS, reason="swing H1 belum cukup")

    last_close = float(h1["close"].iloc[-1])
    h_prev, h_last = highs[-2].price, highs[-1].price
    l_prev, l_last = lows[-2].price, lows[-1].price

    if h_last > h_prev and l_last > l_prev and last_close > l_last:
        leg_high = float(h1["high"].iloc[lows[-1].idx :].max())
        return TrendState(UP, l_last, leg_high, "HH + HL")
    if h_last < h_prev and l_last < l_prev and last_close < h_last:
        leg_low = float(h1["low"].iloc[highs[-1].idx :].min())
        return TrendState(DOWN, leg_low, h_last, "LH + LL")
    return TrendState(SIDEWAYS, reason="struktur campuran / swing tertembus")
