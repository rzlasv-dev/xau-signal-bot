"""
Klasifikasi setup dari formasi candle + zona + trend H1 (DESIGN.md §1.4).
Prioritas: Breakout+retest -> Pullback -> Rejection; satu formasi = satu setup (risiko #14).
"""

from __future__ import annotations

import pandas as pd

from xaubot.analysis.levels import Zone
from xaubot.analysis.patterns import Formation
from xaubot.analysis.trend import SIDEWAYS, TrendState
from xaubot.config import Setups
from xaubot.strategy.models import BREAKOUT_RETEST, PULLBACK, REJECTION, SetupCandidate


def touched_zone(m5: pd.DataFrame, f: Formation, zones: list[Zone], cfg: Setups) -> Zone | None:
    """
    BUY: ekstrem bawah formasi menyentuh zona (<= atas zona + toleransi), tidak menembus terlalu dalam,
    dan candle konfirmasi close kembali di atas zona. Bila beberapa zona cocok, pilih yang paling dekat
    dengan harga close (zona yang benar-benar menahan harga). SELL = cermin.
    """
    conf = m5.iloc[f.conf_idx]
    atr = float(conf["atr"])
    close = float(conf["close"])
    tol, pierce = cfg.touch_tol_atr_m5 * atr, cfg.max_pierce_atr_m5 * atr
    if f.side == "BUY":
        hits = [z for z in zones if f.low <= z.high + tol and f.low >= z.low - pierce and close >= z.high]
        return max(hits, key=lambda z: z.high) if hits else None
    hits = [z for z in zones if f.high >= z.low - tol and f.high <= z.high + pierce and close <= z.low]
    return min(hits, key=lambda z: z.low) if hits else None


def is_breakout_retest(m5: pd.DataFrame, f: Formation, z: Zone, cfg: Setups) -> bool:
    """
    Urutan waktu ketat (risiko #15), dalam `breakout_lookback_bars` candle sebelum formasi:
      1. harga di sisi seberang zona (BUY: close < bawah zona),
      2. candle breakout close menembus zona + buffer,
      3. sejak breakout tidak ada close kembali ke seberang zona (breakout gagal = bukan setup ini).
    """
    start = max(0, f.start_idx - cfg.breakout_lookback_bars)
    window = m5.iloc[start : f.start_idx]
    if len(window) < 2:
        return False
    closes = window["close"].to_numpy(dtype=float)
    atrs = window["atr"].to_numpy(dtype=float)
    buy = f.side == "BUY"
    brk = [
        k
        for k in range(len(window))
        if (
            closes[k] > z.high + cfg.breakout_min_close_atr_m5 * atrs[k]
            if buy
            else closes[k] < z.low - cfg.breakout_min_close_atr_m5 * atrs[k]
        )
    ]

    def other_side(k: int) -> bool:
        return closes[k] < z.low if buy else closes[k] > z.high

    # Breakout mana pun yang sah: sebelumnya harga di seberang, sesudahnya tidak pernah close kembali.
    # (Breakout pertama bisa saja gagal lalu disusul breakout kedua yang sukses.)
    for b in reversed(brk):
        if any(other_side(k) for k in range(b)) and not any(other_side(k) for k in range(b + 1, len(window))):
            return True
    return False


def pullback_depth(f: Formation, trend: TrendState) -> float | None:
    """Kedalaman koreksi formasi terhadap leg H1 terakhir (0 = di puncak leg, 1 = di awal leg)."""
    if trend.leg_low is None or trend.leg_high is None or trend.leg_high <= trend.leg_low:
        return None
    span = trend.leg_high - trend.leg_low
    if f.side == "BUY":
        return (trend.leg_high - f.low) / span
    return (f.high - trend.leg_low) / span


def classify(
    m5: pd.DataFrame, f: Formation, zones: list[Zone], trend: TrendState, cfg: Setups
) -> tuple[SetupCandidate | None, str]:
    zone = touched_zone(m5, f, zones, cfg)
    if zone is None:
        return None, "no_level"
    conf_ts = pd.Timestamp(m5["datetime"].iloc[f.conf_idx])

    if trend.allows(f.side):
        if is_breakout_retest(m5, f, zone, cfg):
            return SetupCandidate(BREAKOUT_RETEST, f, zone, trend, conf_ts), "ok"
        depth = pullback_depth(f, trend)
        if depth is not None and cfg.pullback_min_retrace <= depth <= 1.0:
            return SetupCandidate(PULLBACK, f, zone, trend, conf_ts), "ok"
        return SetupCandidate(REJECTION, f, zone, trend, conf_ts), "ok"
    if trend.direction == SIDEWAYS:
        return SetupCandidate(REJECTION, f, zone, trend, conf_ts), "ok"
    return None, "against_trend"
