"""
Refine M5 (opsional): setelah sinyal 15M terkirim dan harga menyentuh zona, cari M5 CISD + FVG
untuk entry/SL yang lebih tipis. Bersifat informatif; trade yang dilacak tetap sinyal 15M utama.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from xaubot.config import Settings
from xaubot.data.indicators import split_closed_live
from xaubot.market.clock import ensure_utc
from xaubot.strategy.candidates import cisd_level, is_displacement
from xaubot.strategy.models import BUY


@dataclass(frozen=True)
class Refinement:
    signal_id: str
    entry: float
    sl: float
    tp1: float
    rr1: float
    fvg_bot: float
    fvg_top: float
    formed_at: pd.Timestamp


def refine_m5(signal: dict, df5: pd.DataFrame, s: Settings, now: datetime) -> Refinement | None:
    """`signal` = record lifecycle (direction, zone_low, zone_high, sl, tp1, sent_at, id)."""
    if df5 is None or len(df5) < 30:
        return None
    now = ensure_utc(now)
    closed, live = split_closed_live(df5, 5, now)
    if len(closed) < 30:
        return None
    m5 = s.m5
    is_buy = signal["direction"] == BUY
    zone_low, zone_high = float(signal["zone_low"]), float(signal["zone_high"])
    sig_sl, tp1 = float(signal["sl"]), float(signal["tp1"])
    sent_at = pd.Timestamp(signal["sent_at"])

    after = closed[closed["datetime"] >= sent_at]
    if len(after) < 3:
        return None
    touch = (after["low"] <= zone_high) if is_buy else (after["high"] >= zone_low)
    if not touch.any():
        return None
    touch_idx = int(touch.idxmax())
    last = len(closed) - 1
    atr = float(closed["atr"].iloc[-1])
    price_now = float(live["close"]) if live is not None else float(closed["close"].iloc[-1])

    for j in range(max(touch_idx, 1), last):
        c1, c2, c3 = closed.iloc[j - 1], closed.iloc[j], closed.iloc[j + 1]
        if (c2["close"] > c2["open"]) != is_buy:
            continue
        body = abs(float(c2["close"]) - float(c2["open"]))
        rng = float(c2["high"]) - float(c2["low"])
        c2_atr = float(c2["atr"])
        if not is_displacement(
            body,
            rng,
            c2_atr,
            m5.disp_body_atr,
            m5.disp_body_ratio,
            s.strategy.disp_alt_range_atr,
            s.strategy.disp_alt_body_ratio,
            s.strategy.disp_max_range_atr,
        ):
            continue
        fvg_bot, fvg_top = (float(c1["high"]), float(c3["low"])) if is_buy else (float(c3["high"]), float(c1["low"]))
        if fvg_top - fvg_bot < m5.min_fvg_atr * c2_atr:
            continue
        if last - (j + 1) > m5.max_fvg_age_bars:
            continue

        tap = closed.loc[touch_idx:j]
        tap_idx = int(tap["low"].idxmin() if is_buy else tap["high"].idxmax())
        tap_ext = float(closed.loc[tap_idx, "low" if is_buy else "high"])
        if (is_buy and tap_ext <= sig_sl) or (not is_buy and tap_ext >= sig_sl):
            continue
        cisd = cisd_level(closed, tap_idx, signal["direction"])
        win = closed.iloc[j : min(len(closed), j + 3)]["close"]
        if not ((win > cisd).any() if is_buy else (win < cisd).any()):
            continue

        ce = (fvg_bot + fvg_top) / 2.0
        post = closed.iloc[j + 2 :]
        if is_buy:
            if (post["low"] <= ce).any() or price_now <= ce:
                continue
            sl = max(sig_sl, tap_ext - m5.sl_buffer_atr * atr)
        else:
            if (post["high"] >= ce).any() or price_now >= ce:
                continue
            sl = min(sig_sl, tap_ext + m5.sl_buffer_atr * atr + s.costs.spread)
        risk = abs(ce - sl)
        if risk <= 0:
            continue
        rr1 = abs(tp1 - ce) / risk
        if rr1 < m5.min_rr_tp1:
            continue
        return Refinement(
            signal["id"], ce, sl, tp1, rr1, fvg_bot, fvg_top, pd.Timestamp(c3["datetime"]) + pd.Timedelta(minutes=5)
        )
    return None
