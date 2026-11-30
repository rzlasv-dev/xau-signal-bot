"""
State machine trade tunggal (dipakai live lifecycle & backtester -> hasil identik).

Konvensi: OHLC = BID, ASK = BID + spread.
  BUY : fill bila ASK <= entry (low + spread <= entry); SL/TP dinilai di BID.
  SELL: fill bila BID >= entry; SL/TP dinilai di ASK (high/low + spread).
Urutan konservatif dalam satu bar:
  PENDING : fill dicek dulu; bar yang sama juga kena SL -> FILLED lalu SL_HIT. TP tidak diklaim di bar fill.
            Tanpa fill: TP1 tersentuh -> CANCELLED_FRONTRUN; SL tersentuh -> CANCELLED_INVALIDATED.
  FILLED  : SL dicek sebelum TP.
  TP1_HIT : 50% ditutup di TP1, sisa ke breakeven; BE dicek sebelum TP2 (kecuali bar TP1 itu sendiri).
"""

from __future__ import annotations

from dataclasses import dataclass

PENDING, FILLED, TP1_HIT = "PENDING", "FILLED", "TP1_HIT"
TP2_HIT, SL_HIT, CLOSED_BE = "TP2_HIT", "SL_HIT", "CLOSED_BE"
CANCELLED_FRONTRUN = "CANCELLED_FRONTRUN"
CANCELLED_INVALIDATED = "CANCELLED_INVALIDATED"
CANCELLED_BIAS_FLIP = "CANCELLED_BIAS_FLIP"
EXPIRED = "EXPIRED"

OPEN_STATUSES = (PENDING, FILLED, TP1_HIT)
TERMINAL_STATUSES = (
    TP2_HIT,
    SL_HIT,
    CLOSED_BE,
    CANCELLED_FRONTRUN,
    CANCELLED_INVALIDATED,
    CANCELLED_BIAS_FLIP,
    EXPIRED,
)
WIN_STATUSES = (TP1_HIT, TP2_HIT, CLOSED_BE)


@dataclass(frozen=True)
class CostModel:
    spread: float = 0.25
    slippage: float = 0.05


def _rr(trade: dict, target: float) -> float:
    risk = abs(float(trade["entry"]) - float(trade["sl"]))
    return abs(float(target) - float(trade["entry"])) / risk if risk > 0 else 0.0


def _sl_pnl(trade: dict, cost: CostModel) -> float:
    risk = abs(float(trade["entry"]) - float(trade["sl"]))
    return -1.0 - (cost.slippage / risk) if risk > 0 else -1.0


def step_trade(trade: dict, low: float, high: float, bar_ts: str, cost: CostModel) -> list[str]:
    """Memajukan trade satu bar (in-place). Mengembalikan daftar event yang terjadi."""
    status = trade.get("status")
    if status not in OPEN_STATUSES:
        return []
    is_buy = trade["direction"] == "BULLISH"
    entry, sl = float(trade["entry"]), float(trade["sl"])
    tp1, tp2 = float(trade["tp1"]), float(trade["tp2"])
    spr = cost.spread

    if is_buy:
        fill_hit = low + spr <= entry
        sl_hit = low <= sl
        tp1_hit, tp2_hit = high >= tp1, high >= tp2
        be_hit = low <= entry
    else:
        fill_hit = high >= entry
        sl_hit = high + spr >= sl
        tp1_hit, tp2_hit = low + spr <= tp1, low + spr <= tp2
        be_hit = high + spr >= entry

    trade.setdefault("pnl_r", 0.0)
    if status == PENDING:
        if fill_hit:
            trade["status"] = FILLED
            trade["filled_bar_ts"] = bar_ts
            if sl_hit:
                trade["status"] = SL_HIT
                trade["pnl_r"] = _sl_pnl(trade, cost)
                return ["ENTRY_FILLED", SL_HIT]
            return ["ENTRY_FILLED"]
        if tp1_hit:
            trade["status"] = CANCELLED_FRONTRUN
            return [CANCELLED_FRONTRUN]
        if sl_hit:
            trade["status"] = CANCELLED_INVALIDATED
            return [CANCELLED_INVALIDATED]
        return []

    if status == FILLED:
        if sl_hit:
            trade["status"] = SL_HIT
            trade["pnl_r"] = _sl_pnl(trade, cost)
            return [SL_HIT]
        if bar_ts == trade.get("filled_bar_ts"):
            return []
        if tp1_hit:
            trade["status"] = TP1_HIT
            trade["tp1_bar_ts"] = bar_ts
            trade["pnl_r"] = 0.5 * _rr(trade, tp1)
            if tp2_hit:
                trade["status"] = TP2_HIT
                trade["pnl_r"] = 0.5 * _rr(trade, tp1) + 0.5 * _rr(trade, tp2)
                return [TP1_HIT, TP2_HIT]
            return [TP1_HIT]
        return []

    # TP1_HIT
    if bar_ts != trade.get("tp1_bar_ts") and be_hit:
        trade["status"] = CLOSED_BE
        trade["pnl_r"] = 0.5 * _rr(trade, tp1)
        return [CLOSED_BE]
    if tp2_hit:
        trade["status"] = TP2_HIT
        trade["pnl_r"] = 0.5 * _rr(trade, tp1) + 0.5 * _rr(trade, tp2)
        return [TP2_HIT]
    return []
