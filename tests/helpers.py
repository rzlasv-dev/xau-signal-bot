"""Alat bantu tes: settings asli + pembuat candle."""

from __future__ import annotations

import pandas as pd

from xaubot.candles import normalize, with_atr
from xaubot.config import load_settings

S = load_settings()


def bars(rows: list[tuple[float, float, float, float]], start: str = "2026-12-15 08:00", minutes: int = 5) -> pd.DataFrame:
    """rows = [(open, high, low, close), ...] mulai `start` UTC."""
    times = pd.date_range(pd.Timestamp(start, tz="UTC"), periods=len(rows), freq=f"{minutes}min")
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"])
    df.insert(0, "datetime", times)
    return with_atr(normalize(df), S.data.atr_period)


def bar(ts: str, o: float, h: float, lo: float, c: float) -> pd.Series:
    return pd.Series({"datetime": pd.Timestamp(ts, tz="UTC"), "open": o, "high": h, "low": lo, "close": c})
