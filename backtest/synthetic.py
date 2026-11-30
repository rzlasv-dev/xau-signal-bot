"""Generator data XAU/USD sintetis (random walk ber-regime) untuk self-test & tes. BUKAN data pasar asli."""

from __future__ import annotations

import numpy as np
import pandas as pd

from xaubot.data.indicators import add_atr


def generate_m5(seed: int = 1, days: int = 10, start: str = "2026-09-07 00:00", price: float = 2650.0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=days * 288, freq="5min", tz="UTC")
    idx = idx[idx.dayofweek < 5]
    rows = []
    drift, vol = 0.0, 1.0
    for i, ts in enumerate(idx):
        if i % 96 == 0:
            drift = rng.normal(0, 0.06)
            vol = rng.uniform(0.6, 1.6)
        sess = 1.8 if 7 <= ts.hour < 17 else 0.7
        o = price
        c = o + rng.standard_t(4) * vol * sess * 0.6 + drift
        h = max(o, c) + abs(rng.normal(0, 0.35 * vol * sess))
        lo = min(o, c) - abs(rng.normal(0, 0.35 * vol * sess))
        rows.append((ts, o, h, lo, c))
        price = c
    return pd.DataFrame(rows, columns=["datetime", "open", "high", "low", "close"])


def to_15m(df5: pd.DataFrame) -> pd.DataFrame:
    out = (
        df5.set_index("datetime")
        .resample("15min")
        .agg({"open": "first", "high": "max", "low": "min", "close": "last"})
        .dropna()
        .reset_index()
    )
    return out


def generate(seed: int = 1, days: int = 10) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(df15, df5) lengkap dengan kolom atr."""
    df5 = generate_m5(seed, days)
    return add_atr(to_15m(df5)), add_atr(df5)
