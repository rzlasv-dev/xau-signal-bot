"""
Tahap WAJIB 4: rencana trade yang valid.
- Invalidasi (close menembus FVG / ekstrem sweep tersentuh lagi), umur setup.
- Entry: 0.705 bila FVG overlap OTE, selain itu CE FVG. Harga sudah di zona -> IN_ZONE (entry = harga sekarang).
- SL di balik ekstrem sweep + buffer ATR (+ spread untuk SELL karena SL tersentuh di ASK).
- TP dari Draw on Liquidity nyata yang belum tersapu; fallback ekstensi Fib / kelipatan R.
"""

from __future__ import annotations

import pandas as pd

from xaubot.config import Settings
from xaubot.market.context import MarketContext
from xaubot.market.liquidity import is_swept_since
from xaubot.strategy.models import Candidate, Plan


def _overlap(a_low: float, a_high: float, b_low: float, b_high: float) -> bool:
    return max(a_low, b_low) <= min(a_high, b_high)


def _leg_extreme(closed: pd.DataFrame, c: Candidate) -> float:
    """Ekstrem impuls dikunci sampai candle pertama yang kembali menyentuh FVG (anti Fib melar)."""
    if c.is_buy:
        peak = float(closed.iloc[c.origin_idx : c.c3_idx + 1]["high"].max())
        for k in range(c.c3_idx + 1, len(closed)):
            row = closed.iloc[k]
            if row["low"] <= c.fvg_top:
                break
            peak = max(peak, float(row["high"]))
        return peak
    trough = float(closed.iloc[c.origin_idx : c.c3_idx + 1]["low"].min())
    for k in range(c.c3_idx + 1, len(closed)):
        row = closed.iloc[k]
        if row["high"] >= c.fvg_bot:
            break
        trough = min(trough, float(row["low"]))
    return trough


def _targets(
    c: Candidate,
    entry: float,
    risk: float,
    leg_range: float,
    leg_ext: float,
    closed: pd.DataFrame,
    ctx: MarketContext,
    s: Settings,
) -> tuple[float, str, float, str, str | None]:
    sign = 1.0 if c.is_buy else -1.0
    side = "BSL" if c.is_buy else "SSL"
    dols: list[tuple[float, str]] = []
    for pool in ctx.pools_on(side):
        if sign * (pool.price - entry) <= 0:
            continue
        if is_swept_since(pool, closed, pool.formed_at):
            continue
        dols.append((pool.price, pool.name))
    if ctx.dr_1h is not None:
        lvl = ctx.dr_1h.high if c.is_buy else ctx.dr_1h.low
        if sign * (lvl - entry) > 0:
            dols.append((lvl, "1H_RANGE"))
    dols.sort(key=lambda d: sign * d[0])

    floor1 = entry + sign * s.risk.min_rr_tp1 * risk
    obstacle = next((name for price, name in dols if sign * (price - floor1) < 0), None)
    tp1 = next(((p, n) for p, n in dols if sign * (p - floor1) >= 0), None)
    if tp1 is None:
        ext272 = leg_ext + sign * 0.272 * leg_range
        tp1 = (ext272, "Fib -0.272") if sign * (ext272 - floor1) >= 0 else (entry + sign * 2.0 * risk, "2R")

    floor2 = entry + sign * max(s.risk.min_rr_tp2 * risk, abs(tp1[0] - entry) + 0.5 * risk)
    tp2 = next(((p, n) for p, n in dols if sign * (p - floor2) >= 0), None)
    if tp2 is None:
        ext618 = leg_ext + sign * 0.618 * leg_range
        if sign * (ext618 - floor2) >= 0:
            tp2 = (ext618, "Fib -0.618")
        else:
            tp2 = (entry + sign * max(3.0 * risk, abs(floor2 - entry)), "3R")
    return tp1[0], tp1[1], tp2[0], tp2[1], obstacle


def plan_trade(
    c: Candidate,
    closed: pd.DataFrame,
    live: pd.Series | None,
    ctx: MarketContext,
    s: Settings,
) -> tuple[Plan | None, str]:
    """Mengembalikan (Plan, "ok") atau (None, alasan_penolakan)."""
    last = len(closed) - 1
    if last - c.c3_idx > s.strategy.max_setup_age_bars:
        return None, "stale"

    atr = ctx.atr15
    after = closed.iloc[c.c3_idx + 1 :]
    price_now = float(live["close"]) if live is not None else float(closed["close"].iloc[-1])
    live_low = float(live["low"]) if live is not None else price_now
    live_high = float(live["high"]) if live is not None else price_now

    # --- Invalidasi
    if c.is_buy:
        if (after["close"] < c.fvg_bot).any() or (after["low"] <= c.origin_ext).any():
            return None, "invalidated"
        if price_now < c.fvg_bot or live_low <= c.origin_ext:
            return None, "invalidated"
    else:
        if (after["close"] > c.fvg_top).any() or (after["high"] >= c.origin_ext).any():
            return None, "invalidated"
        if price_now > c.fvg_top or live_high >= c.origin_ext:
            return None, "invalidated"

    # --- Fibonacci leg & entry
    leg_ext = _leg_extreme(closed, c)
    leg_low, leg_high = (c.origin_ext, leg_ext) if c.is_buy else (leg_ext, c.origin_ext)
    leg_range = leg_high - leg_low
    if leg_range <= 0:
        return None, "invalidated"

    def level(ratio: float) -> float:
        return leg_high - ratio * leg_range if c.is_buy else leg_low + ratio * leg_range

    p618, p705, p786, p886 = level(0.618), level(0.705), level(0.786), level(0.886)
    ote = _overlap(c.fvg_bot, c.fvg_top, min(p618, p786), max(p618, p786))
    extreme = _overlap(c.fvg_bot, c.fvg_top, min(p786, p886), max(p786, p886))
    if ote:
        entry = min(max(p705, max(c.fvg_bot, min(p618, p786))), min(c.fvg_top, max(p618, p786)))
    else:
        entry = (c.fvg_bot + c.fvg_top) / 2.0

    # --- Status harga terhadap entry
    sign = 1.0 if c.is_buy else -1.0
    drift_max = s.risk.retest_drift_atr * atr
    if c.is_buy:
        touched = (after["low"] <= entry).any() or live_low <= entry
    else:
        touched = (after["high"] >= entry).any() or live_high >= entry
    if sign * (price_now - entry) <= 0:
        entry_mode = "IN_ZONE"
        entry = price_now
    elif touched:
        if sign * (price_now - entry) > drift_max:
            return None, "missed"
        entry_mode = "RETEST"
    else:
        entry_mode = "LIMIT"

    # --- Stop loss & ukuran risiko
    if c.is_buy:
        sl = c.origin_ext - s.risk.sl_buffer_atr * atr
    else:
        sl = c.origin_ext + s.risk.sl_buffer_atr * atr + s.costs.spread
    risk = abs(entry - sl)
    if risk < s.risk.min_sl_atr * atr or risk > s.risk.max_sl_atr * atr:
        return None, "sl_size"

    # --- Target
    tp1, tp1_lbl, tp2, tp2_lbl, obstacle = _targets(c, entry, risk, leg_range, leg_ext, closed, ctx, s)

    # --- Front-run: target sudah tercapai sebelum sinyal
    if c.is_buy:
        if (after["high"] >= tp1).any() or live_high >= tp1:
            return None, "front_run"
    else:
        if (after["low"] <= tp1).any() or live_low <= tp1:
            return None, "front_run"

    plan = Plan(
        entry=entry,
        sl=sl,
        tp1=tp1,
        tp2=tp2,
        tp1_label=tp1_lbl,
        tp2_label=tp2_lbl,
        entry_mode=entry_mode,
        zone_low=c.fvg_bot,
        zone_high=c.fvg_top,
        leg_low=leg_low,
        leg_high=leg_high,
        ote_overlap=ote,
        extreme_overlap=extreme and not ote,
        obstacle=obstacle,
    )
    return plan, "ok"
