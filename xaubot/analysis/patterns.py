"""
Pola candle konfirmasi M5: pin bar & engulfing (risiko #10–#12).
Satu candle hanya boleh menghasilkan satu arah; candle yang memenuhi pola BUY sekaligus SELL dianggap ambigu.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from xaubot.config import Patterns

BUY, SELL = "BUY", "SELL"


@dataclass(frozen=True)
class Formation:
    kind: str  # PIN / ENGULF
    side: str  # BUY / SELL
    start_idx: int  # candle pertama formasi (engulfing = candle sebelumnya)
    conf_idx: int  # candle konfirmasi (yang ditembus untuk entry)
    low: float  # ekstrem formasi (untuk sentuhan level & SL)
    high: float


def _pin(o: float, h: float, lo: float, c: float, cfg: Patterns) -> str | None:
    rng = h - lo
    body = abs(c - o)
    lower = min(o, c) - lo
    upper = h - max(o, c)
    # Hanya perkalian/perbandingan: aman untuk doji (body = 0)
    if (
        lower >= cfg.pin_wick_body_ratio * body
        and lower >= cfg.pin_wick_min_range * rng
        and upper <= cfg.pin_opposite_max_range * rng
    ):
        return BUY
    if (
        upper >= cfg.pin_wick_body_ratio * body
        and upper >= cfg.pin_wick_min_range * rng
        and lower <= cfg.pin_opposite_max_range * rng
    ):
        return SELL
    return None


def _engulf(prev: pd.Series, cur: pd.Series, atr: float, cfg: Patterns) -> str | None:
    po, pc, co, cc = float(prev["open"]), float(prev["close"]), float(cur["open"]), float(cur["close"])
    p_body, c_body = abs(pc - po), abs(cc - co)
    if p_body < cfg.engulf_prev_min_body_atr_m5 * atr or c_body <= p_body:
        return None
    if pc < po and cc > co and co <= pc and cc >= po:
        return BUY
    if pc > po and cc < co and co >= pc and cc <= po:
        return SELL
    return None


def detect(m5: pd.DataFrame, i: int, cfg: Patterns) -> tuple[Formation | None, str]:
    """Pola pada candle konfirmasi `i` (candle closed). Mengembalikan (formasi, alasan)."""
    cur = m5.iloc[i]
    o, h, lo, c = (float(cur[k]) for k in ("open", "high", "low", "close"))
    atr = float(cur["atr"])
    if h - lo < cfg.min_range_atr_m5 * atr:
        return None, "small_candle"

    found: list[Formation] = []
    pin = _pin(o, h, lo, c, cfg)
    if pin:
        found.append(Formation("PIN", pin, i, i, lo, h))
    if i >= 1:
        prev = m5.iloc[i - 1]
        eng = _engulf(prev, cur, atr, cfg)
        if eng and eng != pin:  # pin sudah mewakili arah yang sama -> pakai pin (SL lebih tipis)
            found.append(Formation("ENGULF", eng, i - 1, i, min(lo, float(prev["low"])), max(h, float(prev["high"]))))

    if not found:
        return None, "no_pattern"
    if len({f.side for f in found}) > 1:
        return None, "ambiguous"
    return found[0], "ok"
