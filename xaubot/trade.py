"""
Simulasi status sinyal per candle M5 dengan aturan Bid/Ask (dipakai live dan backtest).
Data = harga BID. ASK = BID + spread.
  BUY : terpicu saat ASK >= entry; SL/TP dinilai di BID.
  SELL: terpicu saat BID <= entry; SL/TP dinilai di ASK.
Konservatif: terpicu dan SL di candle yang sama = kalah; TP tidak dihitung di candle pemicu;
bila SL dan TP tersentuh di candle yang sama, SL yang dihitung.
TP1 -> tutup 50% dan SL pindah ke harga fill (breakeven). Sisa 50% ke TP2.
"""

from __future__ import annotations

import pandas as pd

from xaubot.strategy import Signal

OPEN_STATUSES = ("PENDING", "FILLED", "TP1")
# Status akhir: TP2, BE (TP1 lalu kembali ke fill), SL, EXPIRED (tidak terpicu), CANCELLED (SL duluan)


def _close(sig: Signal, status: str, exit_price: float | None, ts: str) -> None:
    sig.status = status
    sig.closed_at = ts
    if exit_price is not None and sig.fill is not None:
        part = _r(sig, exit_price)
        sig.result_r = round(part if sig.result_r is None else sig.result_r + 0.5 * part, 3)


def _r(sig: Signal, exit_price: float) -> float:
    """R dari fill ke harga keluar, dibagi risiko yang direncanakan."""
    move = (exit_price - sig.fill) if sig.is_buy else (sig.fill - exit_price)
    return move / sig.risk


def step(sig: Signal, bar: pd.Series, spread: float, slippage: float) -> list[str]:
    """Proses satu candle tutup. Mengembalikan daftar event yang terjadi (untuk notifikasi)."""
    events: list[str] = []
    if sig.status not in OPEN_STATUSES:
        return events
    ts = pd.Timestamp(bar["datetime"])
    o, h, lo = float(bar["open"]), float(bar["high"]), float(bar["low"])
    ask_h, ask_lo, ask_o = h + spread, lo + spread, o + spread
    buy = sig.is_buy
    iso = ts.isoformat()

    if sig.status == "PENDING":
        if ts >= pd.Timestamp(sig.valid_until):
            _close(sig, "EXPIRED", None, iso)
            return ["EXPIRED"]
        triggered = ask_h >= sig.entry if buy else lo <= sig.entry
        if not triggered:
            sl_hit = lo <= sig.sl if buy else ask_h >= sig.sl
            if sl_hit:
                _close(sig, "CANCELLED", None, iso)
                return ["CANCELLED"]
            return events
        # Gap melewati entry -> fill di harga open (lebih buruk), ditambah slippage
        fill = max(sig.entry, ask_o) + slippage if buy else min(sig.entry, o) - slippage
        sig.fill, sig.sl_now, sig.status = round(fill, 2), sig.sl, "FILLED"
        events.append("FILLED")
        sl_hit = lo <= sig.sl if buy else ask_h >= sig.sl
        if sl_hit:
            _close(sig, "SL", sig.sl, iso)
            events.append("SL")
        return events

    sl_now = sig.sl_now if sig.sl_now is not None else sig.sl
    sl_hit = lo <= sl_now if buy else ask_h >= sl_now
    tp1_hit = h >= sig.tp1 if buy else ask_lo <= sig.tp1
    tp2_hit = h >= sig.tp2 if buy else ask_lo <= sig.tp2

    if sig.status == "FILLED":
        if sl_hit:
            _close(sig, "SL", sl_now, iso)
            return ["SL"]
        if tp1_hit:
            sig.result_r = round(0.5 * _r(sig, sig.tp1), 3)
            sig.status, sig.sl_now = "TP1", sig.fill
            events.append("TP1")
            if tp2_hit:
                _close(sig, "TP2", sig.tp2, iso)
                events.append("TP2")
        return events

    # status TP1: sisa 50% posisi, SL di breakeven
    if sl_hit:
        _close(sig, "BE", sl_now, iso)
        return ["BE"]
    if tp2_hit:
        _close(sig, "TP2", sig.tp2, iso)
        return ["TP2"]
    return events
