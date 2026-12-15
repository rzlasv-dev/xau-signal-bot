"""State bot di state.json: sinyal (aktif & riwayat), alasan setup ditolak per hari, rekap. Tulis atomik."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from collections import Counter
from datetime import date, timedelta

from xaubot.strategy import Signal
from xaubot.trade import OPEN_STATUSES

log = logging.getLogger(__name__)
VERSION = 3  # bot lama memakai versi 1–2; state lama diabaikan dan bot mulai bersih


def new_state() -> dict:
    return {"version": VERSION, "signals": {}, "funnel": {}, "last_recap_day": None, "market_status": "UNKNOWN"}


def load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return new_state()
    except (OSError, ValueError) as exc:
        log.warning("state.json rusak (%s), mulai dari state kosong.", exc)
        return new_state()
    if not isinstance(data, dict) or data.get("version") != VERSION:
        log.info("Versi state tidak cocok, mulai dari state kosong.")
        return new_state()
    base = new_state()
    base.update(data)
    return base


def save(state: dict, path: str) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".state-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def signals(state: dict) -> list[Signal]:
    return [Signal.from_dict(d) for d in state["signals"].values()]


def open_signals(state: dict) -> list[Signal]:
    return [s for s in signals(state) if s.status in OPEN_STATUSES]


def put(state: dict, sig: Signal) -> None:
    state["signals"][sig.id] = sig.to_dict()


def record_funnel(state: dict, day: str, funnel: dict[str, str]) -> None:
    state["funnel"].setdefault(day, {}).update(funnel)


def prune(state: dict, today: date, keep_days: int) -> None:
    """Buang riwayat lebih tua dari `keep_days` hari trading (sinyal aktif tidak pernah dibuang)."""
    cutoff = (today - timedelta(days=keep_days)).isoformat()
    state["signals"] = {
        k: v for k, v in state["signals"].items() if v["status"] in OPEN_STATUSES or v["trading_day"] >= cutoff
    }
    state["funnel"] = {d: v for d, v in state["funnel"].items() if d >= cutoff}


def daily_stats(state: dict, day: str) -> dict:
    day_sigs = [s for s in signals(state) if s.trading_day == day]
    st = Counter(s.status for s in day_sigs)
    wins = st["TP2"] + st["BE"]  # BE = TP1 sudah kena (50% profit), sisa keluar di breakeven
    losses = st["SL"]
    net = sum(s.result_r or 0.0 for s in day_sigs if s.fill is not None)
    funnel = Counter(state["funnel"].get(day, {}).values())
    return {
        "day": day,
        "total": len(day_sigs),
        "filled": sum(1 for s in day_sigs if s.fill is not None),
        "tp2": st["TP2"],
        "be": st["BE"],
        "tp1_running": st["TP1"],
        "sl": losses,
        "running": st["FILLED"],
        "unfilled": st["EXPIRED"] + st["CANCELLED"],
        "winrate": (100.0 * wins / (wins + losses)) if (wins + losses) else None,
        "net_r": round(net, 2),
        "funnel": dict(funnel.most_common()),
    }
