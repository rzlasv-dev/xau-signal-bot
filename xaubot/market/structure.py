"""
Struktur pasar kausal: swing fractal (dikonfirmasi setelah `right` bar), filter amplitudo bergantian H-L,
Break of Structure berbasis CLOSE, dealing range, dan FVG HTF yang belum dimitigasi.

Semua perhitungan berjalan bar-per-bar sehingga swing/BOS pada bar t hanya memakai informasi <= t.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

BULLISH = "BULLISH"
BEARISH = "BEARISH"
NEUTRAL = "NEUTRAL"


@dataclass(frozen=True)
class Swing:
    idx: int  # bar tempat swing berada
    price: float
    kind: str  # "HIGH" / "LOW"
    confirm_idx: int  # bar saat swing terkonfirmasi (idx + right)


@dataclass(frozen=True)
class Bos:
    direction: str
    idx: int  # bar yang close menembus
    level: float
    swing_idx: int


@dataclass
class StructureResult:
    swings: list[Swing] = field(default_factory=list)
    events: list[Bos] = field(default_factory=list)

    @property
    def trend(self) -> str:
        return self.events[-1].direction if self.events else NEUTRAL

    @property
    def highs(self) -> list[Swing]:
        return [s for s in self.swings if s.kind == "HIGH"]

    @property
    def lows(self) -> list[Swing]:
        return [s for s in self.swings if s.kind == "LOW"]

    def last_swing(self, kind: str, before_idx: int | None = None) -> Swing | None:
        """Swing terakhir yang sudah terkonfirmasi sebelum `before_idx` (eksklusif)."""
        for s in reversed(self.swings):
            if s.kind == kind and (before_idx is None or s.confirm_idx < before_idx):
                return s
        return None


def is_fractal_high(highs, i: int, left: int, right: int) -> bool:
    return all(highs[i] > highs[i - j] for j in range(1, left + 1)) and all(
        highs[i] >= highs[i + j] for j in range(1, right + 1)
    )


def is_fractal_low(lows, i: int, left: int, right: int) -> bool:
    return all(lows[i] < lows[i - j] for j in range(1, left + 1)) and all(
        lows[i] <= lows[i + j] for j in range(1, right + 1)
    )


def analyze_structure(
    df: pd.DataFrame,
    left: int = 2,
    right: int = 2,
    min_leg_atr: float = 1.0,
    bos_buffer_atr: float = 0.05,
) -> StructureResult:
    """Menelusuri bar secara berurutan: konfirmasi fractal, filter amplitudo, lalu deteksi BOS by close."""
    res = StructureResult()
    n = len(df)
    if n < left + right + 1:
        return res

    highs = df["high"].to_numpy(dtype=float)
    lows = df["low"].to_numpy(dtype=float)
    closes = df["close"].to_numpy(dtype=float)
    atrs = df["atr"].to_numpy(dtype=float) if "atr" in df.columns else None
    broken: set[tuple[str, int]] = set()

    def _atr(i: int) -> float:
        return float(atrs[i]) if atrs is not None else 0.0

    def _add(swing: Swing) -> None:
        if not res.swings:
            res.swings.append(swing)
            return
        prev = res.swings[-1]
        if prev.kind == swing.kind:
            more_extreme = swing.price > prev.price if swing.kind == "HIGH" else swing.price < prev.price
            if more_extreme:
                res.swings[-1] = swing
            return
        if abs(swing.price - prev.price) >= min_leg_atr * _atr(swing.idx):
            res.swings.append(swing)

    for t in range(n):
        i = t - right
        if i >= left:
            hi = is_fractal_high(highs, i, left, right)
            lo = is_fractal_low(lows, i, left, right)
            # Bila satu bar sekaligus high & low fractal, urutkan sesuai swing terakhir agar tetap bergantian
            order = []
            if hi:
                order.append(Swing(i, float(highs[i]), "HIGH", t))
            if lo:
                order.append(Swing(i, float(lows[i]), "LOW", t))
            if len(order) == 2 and res.swings and res.swings[-1].kind == "LOW":
                order.reverse()
            for sw in order:
                _add(sw)

        buf = bos_buffer_atr * _atr(t)
        last_high = res.last_swing("HIGH", before_idx=t + 1)
        last_low = res.last_swing("LOW", before_idx=t + 1)
        if last_high and last_high.confirm_idx < t and ("H", last_high.idx) not in broken:
            if closes[t] > last_high.price + buf:
                broken.add(("H", last_high.idx))
                res.events.append(Bos(BULLISH, t, last_high.price, last_high.idx))
        if last_low and last_low.confirm_idx < t and ("L", last_low.idx) not in broken:
            if closes[t] < last_low.price - buf:
                broken.add(("L", last_low.idx))
                res.events.append(Bos(BEARISH, t, last_low.price, last_low.idx))
    return res


@dataclass(frozen=True)
class DealingRange:
    high: float
    low: float

    @property
    def eq(self) -> float:
        return (self.high + self.low) / 2.0

    def position(self, price: float) -> float:
        """0 = di low, 1 = di high."""
        span = self.high - self.low
        return 0.5 if span <= 0 else (price - self.low) / span


def dealing_range(df: pd.DataFrame, structure: StructureResult) -> DealingRange | None:
    """Range dari impuls BOS terakhir (origin -> ekstrem setelah BOS); fallback swing terakhir."""
    if len(df) == 0:
        return None
    if structure.events:
        ev = structure.events[-1]
        seg = df.iloc[ev.swing_idx : ev.idx + 1]
        after = df.iloc[ev.idx :]
        if ev.direction == BULLISH:
            low = float(seg["low"].min())
            high = max(ev.level, float(after["high"].max()))
        else:
            high = float(seg["high"].max())
            low = min(ev.level, float(after["low"].min()))
        if high > low:
            return DealingRange(high, low)
    hs, ls = structure.highs, structure.lows
    if hs and ls and hs[-1].price > ls[-1].price:
        return DealingRange(hs[-1].price, ls[-1].price)
    high, low = float(df["high"].max()), float(df["low"].min())
    return DealingRange(high, low) if high > low else None


@dataclass(frozen=True)
class PDArray:
    tf: str
    direction: str
    bot: float
    top: float

    def contains(self, low: float, high: float) -> bool:
        return max(self.bot, low) <= min(self.top, high)


def unmitigated_fvgs(df: pd.DataFrame, tf: str, min_gap_atr: float = 0.2, lookback: int = 40) -> list[PDArray]:
    """FVG HTF yang belum ditembus close candle berikutnya (bullish: close < bot = mitigasi penuh)."""
    if len(df) < 5:
        return []
    sub = df.iloc[-lookback:].reset_index(drop=True)
    out: list[PDArray] = []
    for i in range(len(sub) - 2):
        c1, c2, c3 = sub.iloc[i], sub.iloc[i + 1], sub.iloc[i + 2]
        atr = float(c2["atr"]) if "atr" in sub.columns else 0.0
        after = sub.iloc[i + 3 :]
        if c2["close"] > c2["open"] and c3["low"] - c1["high"] >= min_gap_atr * atr:
            bot, top = float(c1["high"]), float(c3["low"])
            if len(after) == 0 or not (after["close"] < bot).any():
                out.append(PDArray(tf, BULLISH, bot, top))
        if c2["close"] < c2["open"] and c1["low"] - c3["high"] >= min_gap_atr * atr:
            bot, top = float(c3["high"]), float(c1["low"])
            if len(after) == 0 or not (after["close"] > top).any():
                out.append(PDArray(tf, BEARISH, bot, top))
    return out[-10:]
