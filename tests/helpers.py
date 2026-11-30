"""Skenario pasar buatan tangan untuk tes deterministik."""

from __future__ import annotations

import pandas as pd

from xaubot.data.indicators import add_atr
from xaubot.market.context import MarketContext
from xaubot.market.liquidity import Pool
from xaubot.market.structure import analyze_structure

T0 = pd.Timestamp("2026-11-18 00:00", tz="UTC")
POOL_PRICE = 2595.0


def bar(i: int, o: float, h: float, lo: float, c: float) -> dict:
    return {"datetime": T0 + pd.Timedelta(minutes=15 * i), "open": o, "high": h, "low": lo, "close": c}


def bullish_sweep_scenario(
    after_bars: int = 4, after_low: float = 2603.0, after_high: float = 2607.0, base_bars: int = 110
) -> pd.DataFrame:
    """
    Range 2598–2602 (ATR ~4) -> 2 candle turun -> sweep di bawah pool 2595 (low 2593, close kembali di atas)
    -> displacement naik (FVG 2596.5–2599) -> candle-candle di atas zona.
    Index penting: origin = base_bars + 2, c2 = base_bars + 3, c3 = base_bars + 4.
    """
    rows = []
    for i in range(base_bars):
        o, c = (2599.0, 2601.0) if i % 2 == 0 else (2601.0, 2599.0)
        rows.append(bar(i, o, max(o, c) + 1.0, min(o, c) - 1.0, c))
    b = base_bars
    rows.append(bar(b, 2601.0, 2601.5, 2597.5, 2598.0))  # turun
    rows.append(bar(b + 1, 2598.0, 2598.5, 2595.5, 2596.0))  # turun
    rows.append(bar(b + 2, 2596.0, 2596.5, 2593.0, 2596.5))  # sweep pool 2595, close kembali
    rows.append(bar(b + 3, 2596.5, 2603.5, 2596.0, 2603.0))  # displacement
    rows.append(bar(b + 4, 2603.0, 2605.0, 2599.0, 2604.0))  # c3 -> FVG 2596.5–2599
    for k in range(after_bars):
        rows.append(bar(b + 5 + k, 2604.0, after_high, after_low, 2605.0))
    return add_atr(pd.DataFrame(rows))


def mirror(df: pd.DataFrame, pivot: float = 5200.0) -> pd.DataFrame:
    """Cermin harga (BUY <-> SELL) di sekitar pivot: high/low tertukar."""
    out = df.copy()
    out["open"], out["close"] = pivot - df["open"], pivot - df["close"]
    out["high"], out["low"] = pivot - df["low"], pivot - df["high"]
    return add_atr(out.drop(columns=["atr"]))


def context_for(
    df: pd.DataFrame, pools: list[Pool] | None = None, bias_4h: str = "NEUTRAL", bias_1h: str = "NEUTRAL"
) -> MarketContext:
    return MarketContext(
        now=(df["datetime"].iloc[-1] + pd.Timedelta(minutes=15)).to_pydatetime(),
        atr15=float(df["atr"].iloc[-1]),
        last_close=float(df["close"].iloc[-1]),
        bias_4h=bias_4h,
        bias_1h=bias_1h,
        pools=pools if pools is not None else [Pool("PDL", "SSL", POOL_PRICE, T0)],
        structure_15m=analyze_structure(df, 2, 2, 1.0, 0.05),
    )
