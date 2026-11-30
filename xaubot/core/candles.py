"""Data candle: normalisasi, ATR Wilder, pemisahan closed/live (berbasis timestamp), resample."""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from xaubot.core.clock import ensure_utc

OHLC = ["open", "high", "low", "close"]
COLUMNS = ["datetime", *OHLC]


def empty_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {"datetime": pd.Series(dtype="datetime64[ns, UTC]"), **{c: pd.Series(dtype=float) for c in OHLC}}
    )


def normalize_ohlc(df: pd.DataFrame) -> pd.DataFrame:
    """Urutkan waktu, buang duplikat/NaN/harga tidak valid, datetime UTC, harga float. Risiko #4."""
    if df is None or len(df) == 0:
        return empty_frame()
    out = df.loc[:, COLUMNS].copy()
    out["datetime"] = pd.to_datetime(out["datetime"], utc=True)
    for col in OHLC:
        out[col] = pd.to_numeric(out[col], errors="coerce").astype(float)
    out = out.dropna()
    valid = (out["high"] >= out[["open", "close", "low"]].max(axis=1)) & (
        out["low"] <= out[["open", "close"]].min(axis=1)
    )
    out = out[valid & (out["low"] > 0)]
    return out.drop_duplicates("datetime", keep="last").sort_values("datetime").reset_index(drop=True)


def add_atr(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    out = df.copy()
    if len(out) == 0:
        out["atr"] = pd.Series(dtype=float)
        return out
    prev_close = out["close"].shift()
    tr = pd.concat(
        [out["high"] - out["low"], (out["high"] - prev_close).abs(), (out["low"] - prev_close).abs()], axis=1
    ).max(axis=1)
    out["atr"] = tr.ewm(alpha=1.0 / period, adjust=False).mean().clip(lower=1e-6)
    return out


def split_closed_live(df: pd.DataFrame, tf_minutes: int, now: datetime | None) -> tuple[pd.DataFrame, pd.Series | None]:
    """
    Candle tutup = datetime + timeframe <= now. Mengembalikan (closed, live|None). Risiko #1.
    Bila API belum menerbitkan candle terbaru, live = None dan closed tetap benar.
    """
    if df is None or len(df) == 0:
        return empty_frame(), None
    now_ts = pd.Timestamp(ensure_utc(now))
    mask = (df["datetime"] + pd.Timedelta(minutes=tf_minutes)) <= now_ts
    closed = df.loc[mask].reset_index(drop=True)
    live_rows = df.loc[~mask & (df["datetime"] <= now_ts)]
    return closed, (live_rows.iloc[-1] if len(live_rows) else None)


def resample(df: pd.DataFrame, minutes: int, atr_period: int = 14) -> pd.DataFrame:
    """Resample candle (mis. M5 -> M15/H1) pada batas jam UTC, sama seperti Twelve Data."""
    if len(df) == 0:
        return add_atr(empty_frame(), atr_period)
    key = df["datetime"].dt.floor(f"{minutes}min")
    grouped = df.assign(_k=key).groupby("_k", sort=True)
    out = pd.DataFrame(
        {
            "open": grouped["open"].first(),
            "high": grouped["high"].max(),
            "low": grouped["low"].min(),
            "close": grouped["close"].last(),
        }
    )
    out.index.name = "datetime"
    return add_atr(out.reset_index(), atr_period)
