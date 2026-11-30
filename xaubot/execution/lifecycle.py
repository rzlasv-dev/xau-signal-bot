"""
State persisten (state.json) + lifecycle sinyal. `advance_signal` dan `evaluate_signals` dipakai
bersama oleh bot live dan backtester (risiko #28).
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timedelta

import pandas as pd

from xaubot.config import Settings
from xaubot.core.clock import ensure_utc, trading_day
from xaubot.execution.trade_sim import (
    CANCELLED_INVALIDATED,
    CLOSED_BE,
    ENTRY_FILLED,
    EXPIRED,
    FILLED,
    OPEN_STATUSES,
    PENDING,
    SL_HIT,
    TERMINAL_STATUSES,
    TP1_HIT,
    TP2_HIT,
    CostModel,
    step_trade,
)
from xaubot.strategy.models import SETUP_TEXT, Signal

log = logging.getLogger(__name__)
STATE_VERSION = 1

EVENT_TEXT = {
    ENTRY_FILLED: "Order terpicu — posisi terbuka",
    TP1_HIT: "TP1 tercapai — tutup 50% & geser SL ke entry",
    TP2_HIT: "TP2 tercapai — trade selesai",
    SL_HIT: "Stop loss tersentuh",
    CLOSED_BE: "Sisa posisi tertutup di breakeven",
    CANCELLED_INVALIDATED: "Batal: SL tersentuh sebelum order terpicu",
    EXPIRED: "Kedaluwarsa: order tidak terpicu dalam masa berlaku",
}


# ------------------------------------------------------------------ state
def default_state() -> dict:
    return {
        "version": STATE_VERSION,
        "market_status": "UNKNOWN",
        "sent_ids": [],
        "signals": {},
        "journal": {},
        "funnel": {},
        "last_recap_day": None,
    }


def load_state(path: str) -> dict:
    state = default_state()
    if not os.path.exists(path):
        return state
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict) and raw.get("version") == STATE_VERSION:
            state.update({k: v for k, v in raw.items() if k in state})
        else:
            log.warning("Versi state tidak cocok, mulai dari state kosong.")
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("State tidak terbaca (%s), mulai dari state kosong.", exc)
    return state


def save_state(state: dict, path: str) -> None:
    """Tulis atomik: file sementara lalu rename (risiko #23)."""
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".state-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=1, default=str)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


# ------------------------------------------------------------------ registrasi
def open_signals(state: dict) -> list[dict]:
    return [r for r in state["signals"].values() if r["status"] in OPEN_STATUSES]


def can_send(state: dict, sig: Signal, s: Settings, merge_tol: float) -> str:
    """'ok' atau alasan tidak boleh dikirim (sudah terkirim / batas aktif / zona sedang dipakai). Risiko #22."""
    if sig.id in state["sent_ids"]:
        return "already_sent"
    active = open_signals(state)
    if len(active) >= s.execution.max_open_signals:
        return "max_open"
    zone_mid = sig.setup.zone.center
    for rec in active:
        if rec["side"] == sig.setup.side and abs(float(rec["zone_mid"]) - zone_mid) <= merge_tol:
            return "level_busy"
    return "ok"


def register_signal(state: dict, sig: Signal, now: datetime, s: Settings) -> dict:
    now = ensure_utc(now)
    p, st = sig.plan, sig.setup
    rec = {
        "id": sig.id,
        "side": st.side,
        "setup": st.kind,
        "pattern": st.formation.kind,
        "trend": st.trend.direction,
        "zone_mid": st.zone.center,
        "zone_label": st.zone.label,
        "entry": p.entry,
        "sl": p.sl,
        "tp1": p.tp1,
        "tp2": p.tp2,
        "conf_close": st.conf_close.isoformat(),
        "valid_until": p.valid_until.isoformat(),
        "sent_at": now.isoformat(),
        "trading_day": trading_day(now).isoformat(),
        "status": PENDING,
        "pnl_r": 0.0,
        "last_bar_ts": None,
        "closed_at": None,
    }
    state["signals"][rec["id"]] = rec
    if rec["id"] not in state["sent_ids"]:
        state["sent_ids"].append(rec["id"])
    state["sent_ids"] = state["sent_ids"][-s.lifecycle.max_saved_ids :]
    _journal(state, rec)
    return rec


def _journal(state: dict, rec: dict) -> None:
    day = state["journal"].setdefault(rec["trading_day"], {})
    day[rec["id"]] = {k: rec.get(k) for k in ("side", "setup", "pattern", "status", "pnl_r")}


# ------------------------------------------------------------------ inti lifecycle (live = backtest)
def advance_signal(rec: dict, bars: Iterable[tuple], cost: CostModel, tf_minutes: int = 5) -> list[str]:
    """
    `bars` = (open_ts, open, high, low, is_closed) berurutan.
    - Candle yang tutup sebelum sinyal dikirim diabaikan (anti phantom fill), begitu juga candle sebelum
      candle konfirmasi tutup.
    - Stop order hanya bisa terpicu oleh candle yang dibuka sebelum `valid_until` (risiko #19).
    - `last_bar_ts` maju hanya pada candle closed; candle live dievaluasi ulang di siklus berikutnya.
    """
    sent = pd.Timestamp(rec["sent_at"])
    conf_close = pd.Timestamp(rec["conf_close"])
    valid_until = pd.Timestamp(rec["valid_until"])
    last_ts = pd.Timestamp(rec["last_bar_ts"]) if rec.get("last_bar_ts") else None
    events: list[str] = []
    for open_ts, o, h, lo, is_closed in bars:
        open_ts = pd.Timestamp(open_ts)
        if last_ts is not None and open_ts <= last_ts:
            continue
        if open_ts < conf_close or open_ts + pd.Timedelta(minutes=tf_minutes) <= sent:
            continue
        if rec["status"] == PENDING and open_ts >= valid_until:
            break
        events += step_trade(rec, float(o), float(h), float(lo), open_ts.isoformat(), cost)
        if is_closed:
            rec["last_bar_ts"] = open_ts.isoformat()
            last_ts = open_ts
        if rec["status"] in TERMINAL_STATUSES:
            break
    return events


def bars_from(df: pd.DataFrame, live: pd.Series | None) -> list[tuple]:
    bars = [(r.datetime, r.open, r.high, r.low, True) for r in df.itertuples(index=False)]
    if live is not None:
        bars.append((live["datetime"], live["open"], live["high"], live["low"], False))
    return bars


def evaluate_signals(
    state: dict,
    closed: pd.DataFrame,
    live: pd.Series | None,
    now: datetime,
    s: Settings,
    prune_state: bool = True,
) -> list[dict]:
    """Evaluasi semua sinyal aktif dengan candle M5. Mengembalikan event untuk Telegram."""
    now = ensure_utc(now)
    cost = CostModel(s.costs.spread, s.costs.slippage)
    bars = bars_from(closed, live)
    out: list[dict] = []
    for rec in state["signals"].values():
        if rec["status"] not in OPEN_STATUSES:
            continue
        names = advance_signal(rec, bars, cost)
        if rec["status"] == PENDING and pd.Timestamp(now) >= pd.Timestamp(rec["valid_until"]):
            rec["status"] = EXPIRED
            names.append(EXPIRED)
        if rec["status"] in TERMINAL_STATUSES and not rec.get("closed_at"):
            rec["closed_at"] = now.isoformat()
        if names:
            _journal(state, rec)
        for name in names:
            out.append(
                {
                    "event": name,
                    "text": EVENT_TEXT.get(name, name),
                    **{k: rec.get(k) for k in ("id", "side", "entry", "sl", "tp1", "tp2", "pnl_r", "fill")},
                }
            )
    if prune_state:
        prune(state, now, s)
    return out


# ------------------------------------------------------------------ funnel & rekap
def record_funnel(state: dict, now: datetime, funnel: dict[str, str]) -> None:
    """Satu alasan per candle-arah per hari trading; 'ok' tidak pernah ditimpa."""
    day = state["funnel"].setdefault(trading_day(now).isoformat(), {})
    for key, reason in funnel.items():
        if day.get(key) != "ok":
            day[key] = reason


def daily_stats(state: dict, day: str) -> dict:
    sigs = list(state["journal"].get(day, {}).values())
    by = Counter(x["status"] for x in sigs)
    wins = by[TP1_HIT] + by[TP2_HIT] + by[CLOSED_BE]
    decided = wins + by[SL_HIT]
    return {
        "day": day,
        "total": len(sigs),
        "filled": sum(by[k] for k in (FILLED, TP1_HIT, TP2_HIT, CLOSED_BE, SL_HIT)),
        "tp2": by[TP2_HIT],
        "tp1": by[TP1_HIT],
        "be": by[CLOSED_BE],
        "sl": by[SL_HIT],
        "running": by[FILLED] + by[TP1_HIT],
        "unfilled": by[EXPIRED] + by[CANCELLED_INVALIDATED],
        "winrate": round(100.0 * wins / decided, 1) if decided else 0.0,
        "net_r": round(sum(float(x.get("pnl_r") or 0.0) for x in sigs), 2),
        "by_setup": dict(Counter(SETUP_TEXT.get(x["setup"], x["setup"]) for x in sigs)),
        "funnel": dict(Counter(state["funnel"].get(day, {}).values()).most_common()),
    }


def prune(state: dict, now: datetime, s: Settings) -> None:
    cutoff = (trading_day(now) - timedelta(days=s.lifecycle.journal_days)).isoformat()
    for bucket in ("journal", "funnel"):
        for day in [d for d in state[bucket] if d < cutoff]:
            del state[bucket][day]
    stale = pd.Timestamp(ensure_utc(now) - timedelta(days=3))
    for sid in [
        sid
        for sid, r in state["signals"].items()
        if r["status"] in TERMINAL_STATUSES and r.get("closed_at") and pd.Timestamp(r["closed_at"]) < stale
    ]:
        del state["signals"][sid]
