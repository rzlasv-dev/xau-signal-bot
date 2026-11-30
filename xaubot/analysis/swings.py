"""Swing fractal dengan waktu konfirmasi eksplisit (risiko #5)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

HIGH, LOW = "HIGH", "LOW"


@dataclass(frozen=True)
class Swing:
    idx: int
    ts: pd.Timestamp  # waktu open candle swing
    price: float
    kind: str  # HIGH / LOW
    confirmed_at: pd.Timestamp  # waktu close candle ke-`right` sesudah swing (baru boleh dipakai)


def fractal_swings(df: pd.DataFrame, left: int, right: int, tf_minutes: int) -> list[Swing]:
    """
    Swing high: high lebih tinggi dari `left` candle kiri (ketat) dan >= `right` candle kanan.
    Hanya swing yang sudah punya `right` candle sesudahnya di `df` yang dikembalikan.
    """
    n = len(df)
    out: list[Swing] = []
    if n < left + right + 1:
        return out
    highs = df["high"].to_numpy(dtype=float)
    lows = df["low"].to_numpy(dtype=float)
    for i in range(left, n - right):
        confirmed = pd.Timestamp(df["datetime"].iloc[i + right]) + pd.Timedelta(minutes=tf_minutes)
        ts = pd.Timestamp(df["datetime"].iloc[i])
        if all(highs[i] > highs[i - k] for k in range(1, left + 1)) and all(
            highs[i] >= highs[i + k] for k in range(1, right + 1)
        ):
            out.append(Swing(i, ts, float(highs[i]), HIGH, confirmed))
        if all(lows[i] < lows[i - k] for k in range(1, left + 1)) and all(
            lows[i] <= lows[i + k] for k in range(1, right + 1)
        ):
            out.append(Swing(i, ts, float(lows[i]), LOW, confirmed))
    return out


def alternating(swings: list[Swing], atr: np.ndarray, min_amp_atr: float) -> list[Swing]:
    """
    Rangkaian swing bergantian high-low. Swing searah berturut-turut -> ambil yang lebih ekstrem.
    Swing berlawanan dengan amplitudo < min_amp_atr * ATR diabaikan (noise).
    """
    seq: list[Swing] = []
    for sw in sorted(swings, key=lambda s: (s.idx, s.kind == HIGH)):
        if not seq:
            seq.append(sw)
            continue
        prev = seq[-1]
        if sw.kind == prev.kind:
            if (sw.kind == HIGH and sw.price > prev.price) or (sw.kind == LOW and sw.price < prev.price):
                seq[-1] = sw
            continue
        if abs(sw.price - prev.price) >= min_amp_atr * float(atr[sw.idx]):
            seq.append(sw)
    return seq
