"""Data candle: rapikan OHLC, indikator (ATR Wilder, EMA), pisahkan candle tutup vs berjalan, resample."""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from xaubot.clock import ensure_utc

OHLC = ["open", "high", "low", "close"]


def empty_frame() -> pd.DataFrame:
    return pd.DataFrame({"datetime": pd.Series(dtype="datetime64[ns, UTC]"), **{c: pd.Series(dtype=float) for c in OHLC}})


def normalize(df: pd.DataFrame | None) -> pd.DataFrame:
    """Urut waktu, buang duplikat / NaN / harga tidak masuk akal, datetime UTC, harga float."""
    if df is None or len(df) == 0:
        return empty_frame()
    out = df.loc[:, ["datetime", *OHLC]].copy()
    out["datetime"] = pd.to_datetime(out["datetime"], utc=True)
    for col in OHLC:
        out[col] = pd.to_numeric(out[col], errors="coerce").astype(float)
    out = out.dropna()
    sane = (out["high"] >= out[["open", "close", "low"]].max(axis=1)) & (out["low"] <= out[["open", "close"]].min(axis=1))
    out = out[sane & (out["low"] > 0)]
    return out.drop_duplicates("datetime", keep="last").sort_values("datetime").reset_index(drop=True)


def with_atr(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    out = df.copy()
    if len(out) == 0:
        out["atr"] = pd.Series(dtype=float)
        return out
    prev = out["close"].shift()
    tr = pd.concat([out["high"] - out["low"], (out["high"] - prev).abs(), (out["low"] - prev).abs()], axis=1).max(axis=1)
    out["atr"] = tr.ewm(alpha=1.0 / period, adjust=False).mean().clip(lower=1e-6)
    return out


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def split_closed_live(df: pd.DataFrame, tf_minutes: int, now: datetime | None) -> tuple[pd.DataFrame, pd.Series | None]:
    """Candle tutup = datetime + timeframe <= now. Hanya candle tutup yang boleh dianalisis (anti repaint)."""
    if df is None or len(df) == 0:
        return empty_frame(), None
    now_ts = pd.Timestamp(ensure_utc(now))
    closed_mask = (df["datetime"] + pd.Timedelta(minutes=tf_minutes)) <= now_ts
    closed = df.loc[closed_mask].reset_index(drop=True)
    live = df.loc[~closed_mask & (df["datetime"] <= now_ts)]
    return closed, (live.iloc[-1] if len(live) else None)


def resample(df: pd.DataFrame, minutes: int, atr_period: int = 14) -> pd.DataFrame:
    """Gabung candle (mis. M5 -> H1) pada batas jam UTC, sama seperti Twelve Data."""
    if len(df) == 0:
        return with_atr(empty_frame(), atr_period)
    grouped = df.assign(_k=df["datetime"].dt.floor(f"{minutes}min")).groupby("_k", sort=True)
    out = pd.DataFrame(
        {
            "open": grouped["open"].first(),
            "high": grouped["high"].max(),
            "low": grouped["low"].min(),
            "close": grouped["close"].last(),
        }
    )
    out.index.name = "datetime"
    return with_atr(out.reset_index(), atr_period)
