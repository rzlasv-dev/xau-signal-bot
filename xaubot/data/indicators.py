"""Indikator & transformasi OHLC: ATR Wilder, pemisahan candle closed/live, resample berbasis hari trading."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd

from xaubot.market.clock import ensure_utc, trading_day_start_utc

OHLC = ["open", "high", "low", "close"]


def normalize_ohlc(df: pd.DataFrame) -> pd.DataFrame:
    """Urut waktu, buang duplikat/NaN, kolom datetime UTC, harga float."""
    out = df.copy()
    out["datetime"] = pd.to_datetime(out["datetime"], utc=True)
    for col in OHLC:
        out[col] = pd.to_numeric(out[col], errors="coerce").astype(float)
    out = (
        out.dropna(subset=["datetime", *OHLC])
        .drop_duplicates(subset=["datetime"], keep="last")
        .sort_values("datetime")
        .reset_index(drop=True)
    )
    return out


def add_atr(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    """Menambah kolom `atr` (Wilder). Kosong -> kolom kosong."""
    out = df.copy()
    if len(out) == 0:
        out["atr"] = pd.Series(dtype=float)
        return out
    prev_close = out["close"].shift()
    tr = pd.concat(
        [
            out["high"] - out["low"],
            (out["high"] - prev_close).abs(),
            (out["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    out["atr"] = tr.ewm(alpha=1.0 / period, adjust=False).mean().bfill().clip(lower=1e-6)
    return out


def split_closed_live(
    df: pd.DataFrame, tf_minutes: int, now: datetime | None = None
) -> tuple[pd.DataFrame, pd.Series | None]:
    """
    Memisahkan candle yang SUDAH tutup (datetime + tf <= now) dan candle live terakhir (atau None).
    Berbasis timestamp, bukan iloc[:-1], sehingga aman saat API terlambat mengirim bar baru.
    """
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=["datetime", *OHLC]), None
    now_ts = pd.Timestamp(ensure_utc(now))
    closed_mask = (df["datetime"] + pd.Timedelta(minutes=tf_minutes)) <= now_ts
    closed = df.loc[closed_mask].reset_index(drop=True)
    live_rows = df.loc[~closed_mask]
    live = live_rows.iloc[-1] if len(live_rows) else None
    return closed, live


def _agg(df: pd.DataFrame, key: pd.Series) -> pd.DataFrame:
    # set_axis menjaga dtype tz-aware (key.values akan membuang zona waktu)
    grouped = df.assign(_key=pd.Series(key).set_axis(df.index)).groupby("_key", sort=True)
    out = pd.DataFrame(
        {
            "open": grouped["open"].first(),
            "high": grouped["high"].max(),
            "low": grouped["low"].min(),
            "close": grouped["close"].last(),
            "bar_count": grouped["close"].count(),
        }
    )
    out.index.name = "datetime"
    return out.reset_index()


def resample_hourly(df: pd.DataFrame, atr_period: int = 14, min_bars: int = 2) -> pd.DataFrame:
    """15M -> 1H (jam penuh UTC). Jam dengan < min_bars bar 15M dibuang (anomali rollover)."""
    if len(df) == 0:
        return add_atr(pd.DataFrame(columns=["datetime", *OHLC]), atr_period)
    key = df["datetime"].dt.floor("1h")
    out = _agg(df, key)
    out = out[out["bar_count"] >= min_bars].reset_index(drop=True)
    return add_atr(out.drop(columns=["bar_count"]), atr_period)


def resample_trading_blocks(df: pd.DataFrame, hours: int, atr_period: int = 14) -> pd.DataFrame:
    """
    15M -> blok `hours` jam yang dimulai pada awal hari trading 17:00 NY
    (hours=4 -> 4H gaya broker, hours=24 -> Daily trading day).
    """
    if len(df) == 0:
        return add_atr(pd.DataFrame(columns=["datetime", *OHLC]), atr_period)
    starts = []
    for ts in df["datetime"]:
        dt = ts.to_pydatetime().astimezone(UTC)
        day_start = trading_day_start_utc(dt)
        block = int((dt - day_start).total_seconds() // (hours * 3600))
        starts.append(pd.Timestamp(day_start + timedelta(hours=hours * block)))
    out = _agg(df, pd.Series(starts))
    return add_atr(out.drop(columns=["bar_count"]), atr_period)


def candle_body(row) -> float:
    return abs(float(row["close"]) - float(row["open"]))


def candle_range(row) -> float:
    return float(row["high"]) - float(row["low"])


def safe_float(value, default: float = np.nan) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
