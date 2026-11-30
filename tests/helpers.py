"""Pembuat candle buatan tangan untuk tes deterministik."""

from __future__ import annotations

import pandas as pd

from xaubot.core.candles import add_atr

T0 = pd.Timestamp("2026-12-01 07:00", tz="UTC")  # Selasa 02:00 NY (awal sesi London)


def frame(rows: list[tuple[float, float, float, float]], start: pd.Timestamp = T0, minutes: int = 5) -> pd.DataFrame:
    """rows = [(open, high, low, close), ...] -> DataFrame dengan datetime & atr."""
    df = pd.DataFrame(
        [
            {"datetime": start + pd.Timedelta(minutes=minutes * i), "open": o, "high": h, "low": lo, "close": c}
            for i, (o, h, lo, c) in enumerate(rows)
        ]
    )
    return add_atr(df)


def flat(n: int, mid: float = 2650.0, half_range: float = 1.0) -> list[tuple[float, float, float, float]]:
    """n candle bolak-balik kecil di sekitar `mid` (ATR ~2 x half_range)."""
    out = []
    for i in range(n):
        o, c = (mid - 0.3, mid + 0.3) if i % 2 == 0 else (mid + 0.3, mid - 0.3)
        out.append((o, mid + half_range, mid - half_range, c))
    return out
