"""
Strategi Trend Pullback (DESIGN.md §1). Hanya 5 filter:
  1. Trend H1  : close H1 di atas EMA 50 yang sedang naik = UP (turun = DOWN), selain itu tidak trading.
  2. Pullback  : harga koreksi menyentuh EMA 20 M5 (di candle konfirmasi atau 3 candle sebelumnya).
  3. Konfirmasi: candle M5 searah trend, body cukup, close kembali di sisi trend EMA 20.
  4. Ukuran SL : 0.5–3.0 ATR M5 dan minimal $1.50.
  5. Satu sinyal aktif sekaligus (dicek di engine).
Fungsi `scan` dipakai bot live dan backtest.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime

import pandas as pd

from xaubot.candles import ema, split_closed_live
from xaubot.clock import ensure_utc, in_hours, is_market_closed, is_rollover_break, trading_day
from xaubot.config import Settings

UP, DOWN, NONE = "UP", "DOWN", "NONE"


@dataclass
class Signal:
    id: str
    side: str  # BUY / SELL
    conf_ts: str  # waktu buka candle konfirmasi (ISO UTC)
    entry: float  # BUY: harga ASK buy stop; SELL: harga BID sell stop
    sl: float  # BUY: dinilai di BID; SELL: dinilai di ASK
    tp1: float
    tp2: float
    risk: float
    valid_until: str  # stop order tidak berlaku untuk candle yang dibuka pada/sesudah waktu ini
    trend_note: str
    trading_day: str
    status: str = "PENDING"
    fill: float | None = None
    sl_now: float | None = None
    result_r: float | None = None
    sent_at: str | None = None
    closed_at: str | None = None
    last_bar: str | None = None  # candle M5 terakhir yang sudah diproses untuk status sinyal

    @property
    def is_buy(self) -> bool:
        return self.side == "BUY"

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> Signal:
        return Signal(**d)


@dataclass
class ScanResult:
    signals: list[Signal] = field(default_factory=list)
    funnel: dict[str, str] = field(default_factory=dict)  # "202612151005" -> alasan / "ok"
    trend: str = NONE
    note: str = ""


def h1_trend(h1_closed: pd.DataFrame, s: Settings) -> tuple[str, str]:
    """Arah trend dari candle H1 yang sudah tutup. Mengembalikan (arah, keterangan)."""
    st = s.strategy
    if len(h1_closed) < max(s.data.min_bars, st.ema_trend_h1 + st.ema_slope_bars_h1):
        return NONE, "data H1 belum cukup"
    line = ema(h1_closed["close"], st.ema_trend_h1)
    close, now_ema, past_ema = float(h1_closed["close"].iloc[-1]), float(line.iloc[-1]), float(line.iloc[-1 - st.ema_slope_bars_h1])
    if close > now_ema and now_ema > past_ema:
        return UP, f"Uptrend (harga di atas EMA {st.ema_trend_h1} H1 yang naik)"
    if close < now_ema and now_ema < past_ema:
        return DOWN, f"Downtrend (harga di bawah EMA {st.ema_trend_h1} H1 yang turun)"
    return NONE, "tidak ada trend jelas"


def check_candle(m5: pd.DataFrame, i: int, side: str, s: Settings) -> str:
    """Filter 2 & 3 pada candle konfirmasi `i` (m5 sudah berisi kolom ema & atr)."""
    st = s.strategy
    row = m5.iloc[i]
    o, h, lo, c = (float(row[k]) for k in ("open", "high", "low", "close"))
    atr, line = float(row["atr"]), float(row["ema"])
    window = m5.iloc[max(0, i - st.touch_lookback_bars) : i + 1]
    tol = st.touch_tol_atr * atr
    if side == "BUY":
        touched = bool((window["low"] <= window["ema"] + tol).any())
        confirmed = c > o and c > line
    else:
        touched = bool((window["high"] >= window["ema"] - tol).any())
        confirmed = c < o and c < line
    if not touched:
        return "no_pullback"
    rng = h - lo
    if not confirmed or rng <= 0 or abs(c - o) < st.min_body_ratio * rng:
        return "no_confirmation"
    return "ok"


def plan(m5: pd.DataFrame, i: int, side: str, s: Settings, trend_note: str) -> tuple[Signal | None, str]:
    """Stop order menembus candle konfirmasi, SL di balik swing kecil, TP berbasis R (Filter 4)."""
    ex, spread = s.execution, s.costs.spread
    row = m5.iloc[i]
    atr = float(row["atr"])
    swing = m5.iloc[max(0, i - s.strategy.swing_bars_sl + 1) : i + 1]
    if side == "BUY":
        entry = float(row["high"]) + spread  # buy stop terpicu di ASK
        sl = float(swing["low"].min()) - ex.sl_buffer_atr * atr
        sign = 1.0
    else:
        entry = float(row["low"])  # sell stop terpicu di BID
        sl = float(swing["high"].max()) + ex.sl_buffer_atr * atr + spread  # SL sell tersentuh di ASK
        sign = -1.0
    risk = abs(entry - sl)
    if risk < max(ex.min_sl_atr * atr, ex.min_sl_usd) or risk > ex.max_sl_atr * atr:
        return None, "sl_size"
    conf_ts = pd.Timestamp(row["datetime"])
    conf_close = conf_ts + pd.Timedelta(minutes=5)
    sig = Signal(
        id=f"XAU_{side}_{conf_ts:%Y%m%d_%H%M}",
        side=side,
        conf_ts=conf_ts.isoformat(),
        entry=round(entry, 2),
        sl=round(sl, 2),
        tp1=round(entry + sign * ex.tp1_rr * risk, 2),
        tp2=round(entry + sign * ex.tp2_rr * risk, 2),
        risk=round(risk, 2),
        valid_until=(conf_close + pd.Timedelta(minutes=5 * ex.validity_bars)).isoformat(),
        trend_note=trend_note,
        trading_day=trading_day(conf_close.to_pydatetime()).isoformat(),
    )
    return sig, "ok"


def still_valid(sig: Signal, after: pd.DataFrame, live: pd.Series | None, spread: float, now: datetime) -> str:
    """Cek sebelum kirim: belum kedaluwarsa, belum terpicu, SL belum tersentuh (anti sinyal basi)."""
    if pd.Timestamp(ensure_utc(now)) >= pd.Timestamp(sig.valid_until):
        return "expired"
    bars = after if live is None else pd.concat([after, live.to_frame().T], ignore_index=True)
    if len(bars) == 0:
        return "ok"
    highs, lows = bars["high"].astype(float), bars["low"].astype(float)
    if sig.is_buy:
        if ((highs + spread) >= sig.entry).any():
            return "triggered"
        if (lows <= sig.sl).any():
            return "invalidated"
    else:
        if (lows <= sig.entry).any():
            return "triggered"
        if ((highs + spread) >= sig.sl).any():
            return "invalidated"
    return "ok"


def scan(m5: pd.DataFrame, h1: pd.DataFrame, s: Settings, now: datetime) -> ScanResult:
    now = ensure_utc(now)
    m5c, live = split_closed_live(m5, 5, now)
    h1c, _ = split_closed_live(h1, 60, now)
    if len(m5c) < s.data.min_bars:
        return ScanResult(note=f"Data M5 belum cukup ({len(m5c)} candle).")
    m5c = m5c.assign(ema=ema(m5c["close"], s.strategy.ema_pullback_m5))
    result = ScanResult()

    # Candle yang order-nya masih mungkin berlaku (siklus yang terlewat tetap tertangkap)
    for i in range(max(1, len(m5c) - s.execution.validity_bars), len(m5c)):
        conf_ts = pd.Timestamp(m5c["datetime"].iloc[i])
        conf_close = conf_ts + pd.Timedelta(minutes=5)
        if not in_hours(conf_ts.to_pydatetime(), s.session.signal_hours_ny):
            continue
        if is_market_closed(conf_close.to_pydatetime()) or is_rollover_break(conf_ts.to_pydatetime()):
            continue
        key = f"{conf_ts:%Y%m%d%H%M}"
        # Trend dinilai dari H1 yang sudah tutup saat candle konfirmasi tutup (tanpa melihat masa depan)
        trend, note = h1_trend(h1c[(h1c["datetime"] + pd.Timedelta(minutes=60)) <= conf_close], s)
        result.trend = trend
        if trend == NONE:
            result.funnel[key] = "no_trend"
            continue
        side = "BUY" if trend == UP else "SELL"
        reason = check_candle(m5c, i, side, s)
        if reason != "ok":
            result.funnel[key] = reason
            continue
        sig, reason = plan(m5c, i, side, s, note)
        if sig is None:
            result.funnel[key] = reason
            continue
        status = still_valid(sig, m5c.iloc[i + 1 :], live, s.costs.spread, now)
        result.funnel[key] = status
        if status == "ok":
            result.signals.append(sig)

    result.note = "Setup valid ditemukan." if result.signals else "Belum ada setup valid."
    return result
