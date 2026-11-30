"""
State persisten (state.json) + lifecycle sinyal. Fungsi inti `advance_signal` & `expiry_reason`
dipakai bersama oleh runner live dan backtester agar hasilnya identik.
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
from xaubot.execution.trade_sim import (
    CANCELLED_BIAS_FLIP,
    CLOSED_BE,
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
from xaubot.market.clock import ensure_utc, trading_day
from xaubot.strategy.models import Setup

log = logging.getLogger(__name__)
STATE_VERSION = 1

EVENT_TEXT = {
    "ENTRY_FILLED": "Limit terisi",
    TP1_HIT: "TP1 tercapai — tutup 50% & geser SL ke entry (BE)",
    TP2_HIT: "TP2 tercapai — trade selesai",
    SL_HIT: "Stop loss tersentuh",
    CLOSED_BE: "Sisa posisi tertutup di breakeven",
    "CANCELLED_FRONTRUN": "Batal: TP1 tersentuh sebelum limit terisi",
    "CANCELLED_INVALIDATED": "Batal: SL ditembus sebelum limit terisi",
    CANCELLED_BIAS_FLIP: "Batal: struktur 4H berbalik sebelum limit terisi",
    EXPIRED: "Kedaluwarsa: limit tidak terisi",
}


# ----------------------------------------------------------------- state I/O
def default_state() -> dict:
    return {
        "version": STATE_VERSION,
        "market_status": "UNKNOWN",
        "sent_ids": [],
        "sent_origins": [],
        "signals": {},
        "journal": {},
        "funnel": {},
        "last_recap_day": None,
        "last_dashboard_block": None,
    }


def load_state(path: str) -> dict:
    state = default_state()
    if not os.path.exists(path):
        return state
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            state.update({k: v for k, v in raw.items() if k in state})
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("State rusak/tidak terbaca (%s), mulai dari state kosong.", exc)
    return state


def save_state(state: dict, path: str) -> None:
    """Simpan atomik (tulis file sementara lalu rename) agar tidak korup saat runner dihentikan."""
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".state-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=1, default=str)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def _append_capped(items: list, value: str, cap: int) -> list:
    if value not in items:
        items.append(value)
    return items[-cap:]


# ----------------------------------------------------------------- registrasi
def already_sent(state: dict, setup: Setup) -> bool:
    return setup.id in state["sent_ids"] or setup.origin_key in state["sent_origins"]


def make_record(setup: Setup, now: datetime, kz_label: str, session: str = "") -> dict:
    p, c = setup.plan, setup.candidate
    now = ensure_utc(now)
    return {
        "id": setup.id,
        "origin_key": setup.origin_key,
        "direction": c.direction,
        "entry": p.entry,
        "sl": p.sl,
        "tp1": p.tp1,
        "tp2": p.tp2,
        "tp1_label": p.tp1_label,
        "tp2_label": p.tp2_label,
        "zone_low": p.zone_low,
        "zone_high": p.zone_high,
        "entry_mode": p.entry_mode,
        "grade": setup.grade,
        "score": setup.score,
        "counter_4h": setup.counter_4h,
        "kz": kz_label,
        "session": session,
        "created_at": setup.created_at.isoformat(),
        "sent_at": now.isoformat(),
        "trading_day": trading_day(now).isoformat(),
        "status": PENDING,
        "pnl_r": 0.0,
        "last_bar_ts": None,
        "refine_sent": False,
        "closed_at": None,
    }


def register_signal(state: dict, setup: Setup, now: datetime, kz_label: str, s: Settings, session: str = "") -> dict:
    rec = make_record(setup, now, kz_label, session)
    state["signals"][rec["id"]] = rec
    cap = s.lifecycle.max_saved_ids
    state["sent_ids"] = _append_capped(state["sent_ids"], rec["id"], cap)
    state["sent_origins"] = _append_capped(state["sent_origins"], rec["origin_key"], cap)
    _journal(state, rec)
    return rec


def _journal(state: dict, rec: dict) -> None:
    day = state["journal"].setdefault(rec["trading_day"], {})
    day[rec["id"]] = {
        k: rec.get(k) for k in ("direction", "grade", "score", "status", "pnl_r", "counter_4h", "entry_mode")
    }


# ----------------------------------------------------------------- inti lifecycle (live = backtest)
def expiry_reason(rec: dict, now: datetime, s: Settings) -> str | None:
    """Limit PENDING kedaluwarsa setelah TTL sejak dikirim, atau saat hari trading berganti."""
    if rec["status"] != PENDING:
        return None
    now = ensure_utc(now)
    sent = pd.Timestamp(rec["sent_at"]).to_pydatetime()
    if now - sent > timedelta(minutes=s.lifecycle.signal_ttl_minutes):
        return f"tidak terisi dalam {s.lifecycle.signal_ttl_minutes} menit"
    if trading_day(now).isoformat() != rec["trading_day"]:
        return "hari trading berganti (rollover 17:00 NY)"
    return None


def advance_signal(
    rec: dict,
    bars: Iterable[tuple[pd.Timestamp, float, float, bool]],
    tf_minutes: int,
    cost: CostModel,
) -> list[str]:
    """
    Memajukan satu sinyal dengan bar (open_ts, low, high, is_closed) berurutan.
    - Bar yang sudah TUTUP sebelum sinyal dikirim diabaikan (anti phantom fill).
    - `last_bar_ts` hanya maju pada bar closed; bar live dievaluasi ulang di siklus berikutnya (idempoten).
    """
    sent = pd.Timestamp(rec["sent_at"])
    last_ts = pd.Timestamp(rec["last_bar_ts"]) if rec.get("last_bar_ts") else None
    events: list[str] = []
    for open_ts, low, high, is_closed in bars:
        open_ts = pd.Timestamp(open_ts)
        if last_ts is not None and open_ts <= last_ts:
            continue
        if open_ts + pd.Timedelta(minutes=tf_minutes) <= sent:
            continue
        evs = step_trade(rec, float(low), float(high), open_ts.isoformat(), cost)
        events.extend(evs)
        if is_closed:
            rec["last_bar_ts"] = open_ts.isoformat()
            last_ts = open_ts
        if rec["status"] in TERMINAL_STATUSES:
            break
    return events


def bars_from_df(df: pd.DataFrame, live: pd.Series | None) -> list[tuple[pd.Timestamp, float, float, bool]]:
    bars = [(row.datetime, row.low, row.high, True) for row in df.itertuples(index=False)]
    if live is not None:
        bars.append((live["datetime"], live["low"], live["high"], False))
    return bars


def evaluate_signals(
    state: dict,
    closed: pd.DataFrame,
    live: pd.Series | None,
    tf_minutes: int,
    now: datetime,
    s: Settings,
    bias_4h: str | None = None,
    prune_state: bool = True,
) -> list[dict]:
    """Evaluasi semua sinyal terbuka. Mengembalikan event untuk dikirim ke Telegram.
    Backtester memanggil fungsi yang sama dengan prune_state=False agar riwayat lengkap tersimpan."""
    now = ensure_utc(now)
    cost = CostModel(s.costs.spread, s.costs.slippage)
    out: list[dict] = []
    bars = bars_from_df(closed, live)
    for rec in state["signals"].values():
        if rec["status"] not in OPEN_STATUSES:
            continue
        names = advance_signal(rec, bars, tf_minutes, cost)
        if rec["status"] == PENDING:
            reason = expiry_reason(rec, now, s)
            if reason:
                rec["status"] = EXPIRED
                names.append(EXPIRED)
            elif (
                s.lifecycle.cancel_on_4h_flip
                and bias_4h in ("BULLISH", "BEARISH")
                and not rec.get("counter_4h")
                and bias_4h != rec["direction"]
            ):
                rec["status"] = CANCELLED_BIAS_FLIP
                names.append(CANCELLED_BIAS_FLIP)
        if rec["status"] in TERMINAL_STATUSES and not rec.get("closed_at"):
            rec["closed_at"] = now.isoformat()
        if names:
            _journal(state, rec)
        for name in names:
            out.append(
                {
                    "event": name,
                    "text": EVENT_TEXT.get(name, name),
                    **{k: rec[k] for k in ("id", "direction", "entry", "sl", "tp1", "tp2", "pnl_r", "grade")},
                }
            )
    if prune_state:
        prune(state, now, s)
    return out


# ----------------------------------------------------------------- funnel & rekap
def record_funnel(state: dict, now: datetime, funnel: dict[str, str]) -> None:
    """
    Simpan satu alasan per kandidat per hari trading.
    - "ok" tidak pernah ditimpa (setup yang pernah lolos tetap tercatat lolos).
    - "stale" hanya dicatat bila kandidat belum punya alasan lain (menua bukan penyebab penolakan).
    """
    if not funnel:
        return
    day = state["funnel"].setdefault(trading_day(now).isoformat(), {})
    for key, reason in funnel.items():
        prev = day.get(key)
        if prev is None or (prev != "ok" and (reason == "ok" or reason != "stale")):
            day[key] = reason


def funnel_counts(state: dict, day: str) -> Counter:
    return Counter(state["funnel"].get(day, {}).values())


def daily_stats(state: dict, day: str) -> dict:
    sigs = list(state["journal"].get(day, {}).values())
    by = Counter(x["status"] for x in sigs)
    wins = by[TP1_HIT] + by[TP2_HIT] + by[CLOSED_BE]
    decided = wins + by[SL_HIT]
    return {
        "day": day,
        "total": len(sigs),
        "tp2": by[TP2_HIT],
        "tp1": by[TP1_HIT],
        "be": by[CLOSED_BE],
        "sl": by[SL_HIT],
        "running": by[FILLED],
        "pending": by[PENDING],
        "unfilled": sum(by[k] for k in ("CANCELLED_FRONTRUN", "CANCELLED_INVALIDATED", CANCELLED_BIAS_FLIP, EXPIRED)),
        "winrate": round(100.0 * wins / decided, 1) if decided else 0.0,
        "net_r": round(sum(float(x.get("pnl_r", 0.0)) for x in sigs), 2),
        "by_grade": dict(Counter(x["grade"] for x in sigs)),
        "funnel": dict(funnel_counts(state, day).most_common()),
    }


def prune(state: dict, now: datetime, s: Settings) -> None:
    now = ensure_utc(now)
    cutoff = (trading_day(now) - timedelta(days=s.lifecycle.journal_days)).isoformat()
    for bucket in ("journal", "funnel"):
        for day in [d for d in state[bucket] if d < cutoff]:
            state[bucket].pop(day, None)
    stale = now - timedelta(days=3)
    for sid in [
        sid
        for sid, rec in state["signals"].items()
        if rec["status"] in TERMINAL_STATUSES
        and rec.get("closed_at")
        and pd.Timestamp(rec["closed_at"]).to_pydatetime() < stale
    ]:
        state["signals"].pop(sid, None)


def has_open_signals(state: dict) -> bool:
    return any(r["status"] in OPEN_STATUSES for r in state["signals"].values())
