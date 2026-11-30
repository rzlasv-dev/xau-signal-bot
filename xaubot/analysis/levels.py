"""
Level support/resistance bertimestamp + penggabungan menjadi zona.
Setiap sumber level menyimpan `formed_at`; zona dibangun hanya dari sumber yang sudah terbentuk
sebelum candle konfirmasi dibuka (risiko #6, #9). Lebar zona dibatasi (risiko #7).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from xaubot.analysis.swings import HIGH, fractal_swings
from xaubot.config import Levels
from xaubot.core.clock import trading_day, trading_day_start_utc, trading_week_key


@dataclass(frozen=True)
class LevelSource:
    price: float
    kind: str  # H1_SWING, PDH, PDL, DAY_OPEN, PWH, PWL, M15_SWING
    formed_at: pd.Timestamp


@dataclass(frozen=True)
class Zone:
    low: float
    high: float
    sources: tuple[LevelSource, ...]

    @property
    def center(self) -> float:
        return (self.low + self.high) / 2.0

    @property
    def label(self) -> str:
        kinds = list(dict.fromkeys(s.kind for s in self.sources))
        return "+".join(kinds)


def h1_swing_sources(h1: pd.DataFrame, cfg: Levels) -> list[LevelSource]:
    """Swing H1 (±lookback) yang disentuh >= h1_min_touches kali. formed_at = saat syarat sentuhan terpenuhi."""
    sub = h1.iloc[-cfg.h1_lookback_bars :].reset_index(drop=True)
    if len(sub) < 10:
        return []
    tol = cfg.h1_touch_tol_atr_h1 * float(sub["atr"].iloc[-1])
    highs = sub["high"].to_numpy(dtype=float)
    lows = sub["low"].to_numpy(dtype=float)
    close_times = sub["datetime"] + pd.Timedelta(minutes=60)
    out: list[LevelSource] = []
    for sw in fractal_swings(sub, cfg.h1_swing_left, cfg.h1_swing_right, 60):
        p = sw.price
        touches = [
            j
            for j in range(len(sub))
            if abs(j - sw.idx) >= cfg.h1_touch_gap_bars and (abs(highs[j] - p) <= tol or abs(lows[j] - p) <= tol)
        ]
        needed = cfg.h1_min_touches - 1
        if len(touches) < needed:
            continue
        formed = sw.confirmed_at
        if needed > 0:
            formed = max(formed, pd.Timestamp(close_times.iloc[touches[needed - 1]]))
        out.append(LevelSource(p, "H1_SWING", formed))
    return out


def daily_sources(h1: pd.DataFrame, now: datetime) -> list[LevelSource]:
    """PDH/PDL & open hari ini (hari trading 17:00 NY), PWH/PWL (minggu trading lalu) dari H1 closed."""
    if len(h1) == 0:
        return []
    bar_times = [ts.to_pydatetime() for ts in h1["datetime"]]
    days = pd.Series([trading_day(t) for t in bar_times], index=h1.index)
    weeks = pd.Series([trading_week_key(t) for t in bar_times], index=h1.index)
    today = trading_day(now)
    day_start = pd.Timestamp(trading_day_start_utc(now))
    out: list[LevelSource] = []

    prior = h1[days < today]
    if len(prior):
        counts = prior.groupby(days[prior.index]).size()
        valid = [d for d, c in counts.items() if c >= 8]
        if valid:
            prev = prior[days[prior.index] == max(valid)]
            out.append(LevelSource(float(prev["high"].max()), "PDH", day_start))
            out.append(LevelSource(float(prev["low"].min()), "PDL", day_start))

    today_bars = h1[days == today]
    if len(today_bars):
        first = today_bars.iloc[0]
        out.append(LevelSource(float(first["open"]), "DAY_OPEN", pd.Timestamp(first["datetime"])))

    this_week = trading_week_key(now)
    prev_weeks = h1[weeks.map(lambda w: w < this_week)]
    if len(prev_weeks):
        last_week = max(weeks[prev_weeks.index])
        wk = prev_weeks[weeks[prev_weeks.index].map(lambda w: w == last_week)]
        cur_week_bars = h1[weeks.map(lambda w: w == this_week)]
        formed = pd.Timestamp(cur_week_bars["datetime"].iloc[0]) if len(cur_week_bars) else day_start
        out.append(LevelSource(float(wk["high"].max()), "PWH", formed))
        out.append(LevelSource(float(wk["low"].min()), "PWL", formed))
    return out


def m15_swing_sources(m15: pd.DataFrame, cfg: Levels) -> list[LevelSource]:
    sub = m15.iloc[-cfg.m15_lookback_bars :].reset_index(drop=True)
    return [
        LevelSource(sw.price, "M15_SWING", sw.confirmed_at)
        for sw in fractal_swings(sub, cfg.m15_swing_left, cfg.m15_swing_right, 15)
    ]


def build_zones(sources: list[LevelSource], atr_h1: float, cfg: Levels, as_of: pd.Timestamp) -> list[Zone]:
    """Gabungkan sumber yang sudah terbentuk (formed_at <= as_of) menjadi zona dengan lebar terbatas."""
    merge_tol = cfg.merge_tol_atr_h1 * atr_h1
    max_width = cfg.zone_max_width_atr_h1 * atr_h1
    ready = sorted((s for s in sources if s.formed_at <= as_of), key=lambda s: s.price)
    zones: list[Zone] = []
    group: list[LevelSource] = []
    for src in ready:
        if group and src.price - group[-1].price <= merge_tol and src.price - group[0].price <= max_width:
            group.append(src)
            continue
        if group:
            zones.append(Zone(group[0].price, group[-1].price, tuple(group)))
        group = [src]
    if group:
        zones.append(Zone(group[0].price, group[-1].price, tuple(group)))
    return zones


__all__ = ["HIGH", "LevelSource", "Zone", "build_zones", "daily_sources", "h1_swing_sources", "m15_swing_sources"]
