"""
State machine stop order (dipakai bot live & backtest -> hasil identik). Risiko #17, #18, #20.

Konvensi harga: OHLC = BID, ASK = BID + spread.
  BUY : buy stop terpicu bila ASK high >= entry; fill = max(entry, ASK open) (gap -> harga lebih buruk).
        SL/TP/BE dinilai di BID. Keluar SL = min(sl, BID open) - slippage.
  SELL: sell stop terpicu bila BID low <= entry; fill = min(entry, BID open).
        SL/TP/BE dinilai di ASK. Keluar SL = max(sl, ASK open) + slippage.
Hasil dalam satuan R = jarak entry–SL rencana.
Urutan konservatif dalam satu candle:
  PENDING : terpicu dulu; bila candle yang sama juga kena SL -> kalah. TP tidak dihitung di candle pemicu.
            Tidak terpicu tapi SL tersentuh -> CANCELLED_INVALIDATED.
  FILLED  : SL sebelum TP.
  TP1_HIT : 50% ditutup di TP1, SL sisa = harga fill. BE dicek sebelum TP2 (kecuali candle TP1 itu sendiri).
"""

from __future__ import annotations

from dataclasses import dataclass

PENDING, FILLED, TP1_HIT = "PENDING", "FILLED", "TP1_HIT"
TP2_HIT, SL_HIT, CLOSED_BE = "TP2_HIT", "SL_HIT", "CLOSED_BE"
CANCELLED_INVALIDATED, EXPIRED = "CANCELLED_INVALIDATED", "EXPIRED"
ENTRY_FILLED = "ENTRY_FILLED"

OPEN_STATUSES = (PENDING, FILLED, TP1_HIT)
TERMINAL_STATUSES = (TP2_HIT, SL_HIT, CLOSED_BE, CANCELLED_INVALIDATED, EXPIRED)
WIN_STATUSES = (TP1_HIT, TP2_HIT, CLOSED_BE)


@dataclass(frozen=True)
class CostModel:
    spread: float = 0.25
    slippage: float = 0.05


def step_trade(t: dict, o: float, h: float, lo: float, bar_ts: str, cost: CostModel) -> list[str]:
    """Memajukan trade satu candle (mengubah `t`). Mengembalikan event yang terjadi."""
    status = t["status"]
    if status not in OPEN_STATUSES:
        return []
    buy = t["side"] == "BUY"
    entry, sl, tp1, tp2 = (float(t[k]) for k in ("entry", "sl", "tp1", "tp2"))
    unit = abs(entry - sl)  # 1R rencana
    spr, slip = cost.spread, cost.slippage
    sign = 1.0 if buy else -1.0

    # Harga yang relevan per sisi: BUY keluar di BID, SELL keluar di ASK
    ex_open, ex_high, ex_low = (o, h, lo) if buy else (o + spr, h + spr, lo + spr)
    sl_hit = ex_low <= sl if buy else ex_high >= sl

    def r(price: float) -> float:
        return sign * (price - float(t["fill"])) / unit

    def sl_exit() -> float:
        return (min(sl, ex_open) - slip) if buy else (max(sl, ex_open) + slip)

    events: list[str] = []
    if status == PENDING:
        triggered = (h + spr >= entry) if buy else (lo <= entry)
        if not triggered:
            if sl_hit:
                t["status"] = CANCELLED_INVALIDATED
                return [CANCELLED_INVALIDATED]
            return []
        t["fill"] = max(entry, o + spr) if buy else min(entry, o)
        t["filled_bar_ts"] = bar_ts
        t["status"] = FILLED
        events.append(ENTRY_FILLED)
        if sl_hit:
            t["status"] = SL_HIT
            t["pnl_r"] = r(sl_exit())
            events.append(SL_HIT)
        return events

    fill = float(t["fill"])
    tp1_hit = ex_high >= tp1 if buy else ex_low <= tp1
    tp2_hit = ex_high >= tp2 if buy else ex_low <= tp2

    if status == FILLED:
        if sl_hit:
            t["status"] = SL_HIT
            t["pnl_r"] = r(sl_exit())
            return [SL_HIT]
        if bar_ts == t.get("filled_bar_ts") or not tp1_hit:
            return []
        t["status"] = TP1_HIT
        t["tp1_bar_ts"] = bar_ts
        t["pnl_r"] = 0.5 * r(tp1)
        events.append(TP1_HIT)
        if tp2_hit:
            t["status"] = TP2_HIT
            t["pnl_r"] = 0.5 * r(tp1) + 0.5 * r(tp2)
            events.append(TP2_HIT)
        return events

    # TP1_HIT: sisa 50% dengan SL di harga fill
    be_hit = ex_low <= fill if buy else ex_high >= fill
    if bar_ts != t.get("tp1_bar_ts") and be_hit:
        t["status"] = CLOSED_BE
        t["pnl_r"] = 0.5 * r(tp1)
        return [CLOSED_BE]
    if tp2_hit:
        t["status"] = TP2_HIT
        t["pnl_r"] = 0.5 * r(tp1) + 0.5 * r(tp2)
        return [TP2_HIT]
    return []
