"""
Peta kolam likuiditas bertimestamp (`formed_at`): PDH/PDL, PWH/PWL, Asia, London, EQH/EQL (1H),
dan swing 15M terkonfirmasi. Level hanya sah "disapu" oleh candle SETELAH formed_at.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import pandas as pd

from xaubot.market.clock import NY_TZ, ensure_utc, trading_day, trading_day_start_utc
from xaubot.market.structure import StructureResult

SESSION_POOLS = {"PDH", "PDL", "PWH", "PWL", "ASIA_HIGH", "ASIA_LOW", "LONDON_HIGH", "LONDON_LOW", "EQH", "EQL"}


@dataclass(frozen=True)
class Pool:
    name: str
    side: str  # "BSL" (di atas harga) / "SSL" (di bawah harga)
    price: float
    formed_at: pd.Timestamp  # UTC

    @property
    def is_session(self) -> bool:
        return self.name in SESSION_POOLS


def _tday_starts(df: pd.DataFrame) -> pd.Series:
    return pd.Series(
        [pd.Timestamp(trading_day_start_utc(ts.to_pydatetime())) for ts in df["datetime"]],
        index=df.index,
    )


def session_pools(df15: pd.DataFrame, df1d: pd.DataFrame | None, now: datetime) -> list[Pool]:
    """Pool PDH/PDL, PWH/PWL, Asia & London dari candle 15M closed (+ daily untuk mingguan)."""
    now = ensure_utc(now)
    pools: list[Pool] = []
    if len(df15) == 0:
        return pools

    day_start = pd.Timestamp(trading_day_start_utc(now))
    starts = _tday_starts(df15)
    today = df15[starts == day_start]
    prior = df15[starts < day_start]

    # PDH/PDL: hari trading sebelumnya dengan minimal 8 bar 15M
    if len(prior):
        counts = prior.groupby(starts[prior.index])["close"].count()
        valid = [d for d, c in counts.items() if c >= 8]
        if valid:
            prev = prior[starts[prior.index] == max(valid)]
            pools.append(Pool("PDH", "BSL", float(prev["high"].max()), day_start))
            pools.append(Pool("PDL", "SSL", float(prev["low"].min()), day_start))

    # PWH/PWL: minggu trading sebelumnya dari daily (label + 1 hari agar candle Minggu ikut minggu baru)
    if df1d is not None and len(df1d) >= 5:
        d1 = df1d[(df1d["datetime"] + pd.Timedelta(days=1)) <= pd.Timestamp(now)]
        if len(d1):
            iso = (d1["datetime"] + pd.Timedelta(days=1)).dt.isocalendar()
            week_key = iso["year"].astype(int) * 100 + iso["week"].astype(int)
            cur = trading_day(now).isocalendar()
            cur_key = int(cur[0]) * 100 + int(cur[1])
            prev_mask = week_key < cur_key
            if prev_mask.any():
                target = int(week_key[prev_mask].max())
                wk = d1[prev_mask & (week_key == target)]
                formed = pd.Timestamp(wk["datetime"].max()) + pd.Timedelta(days=1)
                pools.append(Pool("PWH", "BSL", float(wk["high"].max()), formed))
                pools.append(Pool("PWL", "SSL", float(wk["low"].min()), formed))

    if len(today):
        ny_hour = today["datetime"].dt.tz_convert(NY_TZ).dt.hour
        now_ny_hour = now.astimezone(NY_TZ).hour
        # Asia 19:00–23:59 NY, terbentuk penuh pukul 00:00 NY
        asia = today[ny_hour >= 19]
        if 0 <= now_ny_hour < 17 and len(asia) >= 4:
            formed = pd.Timestamp(day_start + timedelta(hours=7))
            pools.append(Pool("ASIA_HIGH", "BSL", float(asia["high"].max()), formed))
            pools.append(Pool("ASIA_LOW", "SSL", float(asia["low"].min()), formed))
        # London 02:00–04:59 NY, terbentuk penuh pukul 05:00 NY
        ldn = today[(ny_hour >= 2) & (ny_hour < 5)]
        if 5 <= now_ny_hour < 17 and len(ldn) >= 4:
            formed = pd.Timestamp(day_start + timedelta(hours=12))
            pools.append(Pool("LONDON_HIGH", "BSL", float(ldn["high"].max()), formed))
            pools.append(Pool("LONDON_LOW", "SSL", float(ldn["low"].min()), formed))
    return pools


def equal_level_pools(df1h: pd.DataFrame, structure_1h: StructureResult, tol_atr: float) -> list[Pool]:
    """EQH/EQL: dua swing 1H berjarak >= 2 bar dengan selisih <= tol_atr * ATR, belum ditembus."""
    pools: list[Pool] = []
    if len(df1h) < 12:
        return pools
    tol = tol_atr * float(df1h["atr"].iloc[-1])
    for kind, name, side in (("HIGH", "EQH", "BSL"), ("LOW", "EQL", "SSL")):
        swings = [s for s in structure_1h.swings if s.kind == kind]
        best = None
        for a in range(len(swings) - 1):
            for b in range(a + 1, len(swings)):
                s1, s2 = swings[a], swings[b]
                if s2.idx - s1.idx < 2 or abs(s1.price - s2.price) > tol:
                    continue
                level = max(s1.price, s2.price) if kind == "HIGH" else min(s1.price, s2.price)
                after = df1h.iloc[s2.confirm_idx + 1 :]
                taken = (after["high"] > level).any() if kind == "HIGH" else (after["low"] < level).any()
                if not taken:
                    formed = pd.Timestamp(df1h["datetime"].iloc[s2.confirm_idx]) + pd.Timedelta(hours=1)
                    best = Pool(name, side, level, formed)
        if best:
            pools.append(best)
    return pools


def swing_pools(df15: pd.DataFrame, structure_15m: StructureResult, count: int = 3) -> list[Pool]:
    """Swing high/low 15M terkonfirmasi terakhir (formed_at = close bar konfirmasi)."""
    pools: list[Pool] = []
    for kind, side, name in (("HIGH", "BSL", "15M_HIGH"), ("LOW", "SSL", "15M_LOW")):
        swings = [s for s in structure_15m.swings if s.kind == kind][-count:]
        for s in swings:
            formed = pd.Timestamp(df15["datetime"].iloc[s.confirm_idx]) + pd.Timedelta(minutes=15)
            pools.append(Pool(name, side, s.price, formed))
    return pools


def is_swept_since(pool: Pool, df: pd.DataFrame, since: pd.Timestamp) -> bool:
    """True bila ada candle setelah `since` yang menembus level pool."""
    seg = df[df["datetime"] >= since]
    if len(seg) == 0:
        return False
    if pool.side == "BSL":
        return bool((seg["high"] > pool.price).any())
    return bool((seg["low"] < pool.price).any())
