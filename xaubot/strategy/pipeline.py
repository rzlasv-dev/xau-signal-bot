"""
Satu scan: data closed -> trend H1 -> level -> pola M5 -> setup -> rencana -> validasi sebelum kirim.
Fungsi yang sama dipakai bot live dan backtester (risiko #28).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from xaubot.analysis.levels import build_zones, daily_sources, h1_swing_sources, m15_swing_sources
from xaubot.analysis.patterns import detect
from xaubot.analysis.trend import TrendState, h1_trend
from xaubot.config import Settings
from xaubot.core.candles import split_closed_live
from xaubot.core.clock import ensure_utc, in_hours, is_market_closed, is_rollover_break
from xaubot.strategy.models import Plan, Signal
from xaubot.strategy.planner import plan_trade
from xaubot.strategy.setups import classify


@dataclass
class ScanResult:
    signals: list[Signal] = field(default_factory=list)
    funnel: dict[str, str] = field(default_factory=dict)  # "BUY_202612011430" -> alasan / "ok"
    trend: TrendState | None = None
    atr_h1: float = 0.0
    note: str = ""


def pending_status(
    plan: Plan, is_buy: bool, after: pd.DataFrame, live: pd.Series | None, spread: float, now: datetime
) -> str:
    """
    Validasi sebelum kirim (risiko #2, #24): order belum kedaluwarsa, belum terpicu, SL belum tersentuh,
    dan harga sekarang masih di sisi yang benar dari entry (stop order masih bisa dipasang).
    """
    if pd.Timestamp(ensure_utc(now)) >= plan.valid_until:
        return "expired"
    bars = after if live is None else pd.concat([after, live.to_frame().T], ignore_index=True)
    if len(bars):
        highs = bars["high"].astype(float)
        lows = bars["low"].astype(float)
        if is_buy:
            if ((highs + spread) >= plan.entry).any():
                return "triggered"
            if (lows <= plan.sl).any():
                return "invalidated"
        else:
            if (lows <= plan.entry).any():
                return "triggered"
            if ((highs + spread) >= plan.sl).any():
                return "invalidated"
    return "ok"


def scan(m5: pd.DataFrame, m15: pd.DataFrame, h1: pd.DataFrame, s: Settings, now: datetime) -> ScanResult:
    now = ensure_utc(now)
    m5c, m5_live = split_closed_live(m5, 5, now)
    m15c, _ = split_closed_live(m15, 15, now)
    h1c, _ = split_closed_live(h1, 60, now)
    need = s.data.min_bars
    if min(len(m5c), len(m15c), len(h1c)) < need:  # risiko #13
        return ScanResult(note=f"Data belum cukup (M5 {len(m5c)}, M15 {len(m15c)}, H1 {len(h1c)}; minimal {need}).")

    trend = h1_trend(h1c, s.trend)
    atr_h1 = float(h1c["atr"].iloc[-1])
    sources = h1_swing_sources(h1c, s.levels) + daily_sources(h1c, now) + m15_swing_sources(m15c, s.levels)
    result = ScanResult(trend=trend, atr_h1=atr_h1)

    # Hanya candle konfirmasi yang order-nya masih mungkin berlaku (<= validity_bars candle terakhir)
    first = max(1, len(m5c) - s.execution.validity_bars)
    for i in range(first, len(m5c)):
        conf_ts = pd.Timestamp(m5c["datetime"].iloc[i])
        conf_close = conf_ts + pd.Timedelta(minutes=5)
        if not in_hours(conf_ts.to_pydatetime(), s.session.signal_hours_ny):
            continue
        if is_market_closed(conf_close.to_pydatetime()) or is_rollover_break(conf_ts.to_pydatetime()):
            continue

        formation, reason = detect(m5c, i, s.patterns)
        if formation is None:
            if reason == "ambiguous":
                result.funnel[f"ANY_{conf_ts:%Y%m%d%H%M}"] = reason
            continue
        key = f"{formation.side}_{conf_ts:%Y%m%d%H%M}"

        as_of = pd.Timestamp(m5c["datetime"].iloc[formation.start_idx])  # level harus terbentuk sebelum formasi
        zones = build_zones(sources, atr_h1, s.levels, as_of)
        setup, reason = classify(m5c, formation, zones, trend, s.setups)
        if setup is None:
            result.funnel[key] = reason
            continue
        plan, reason = plan_trade(setup, m5c, zones, s)
        if plan is None:
            result.funnel[key] = reason
            continue
        status = pending_status(plan, setup.is_buy, m5c.iloc[i + 1 :], m5_live, s.costs.spread, now)
        result.funnel[key] = status
        if status == "ok":
            result.signals.append(Signal(setup, plan))

    result.note = "Setup valid ditemukan." if result.signals else "Belum ada setup valid."
    return result
