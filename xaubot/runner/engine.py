"""
Satu siklus kerja bot (dipakai mode relay, daemon, once):
pasar tutup/rollover -> data -> lifecycle sinyal aktif -> scan setup baru -> kirim -> simpan state.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime
from typing import Protocol

import pandas as pd

from xaubot.config import Settings
from xaubot.core.candles import split_closed_live
from xaubot.core.clock import ensure_utc, in_hours, is_market_closed, is_rollover_break, recap_day_due, trading_day
from xaubot.execution import lifecycle as lc
from xaubot.notify import messages as msg
from xaubot.strategy.pipeline import scan

log = logging.getLogger(__name__)


class DataProvider(Protocol):
    def fetch(
        self, symbol: str, interval: str, outputsize: int, cache_ttl: int = 0, min_bars: int = 20
    ) -> pd.DataFrame | None: ...


class Sender(Protocol):
    def send(self, html_text: str) -> bool: ...


class Engine:
    def __init__(self, settings: Settings, data: DataProvider, sender: Sender, state_path: str | None = None):
        self.s = settings
        self.data = data
        self.sender = sender
        self.state_path = state_path or settings.runtime.state_file
        self.state = lc.load_state(self.state_path)
        self.scan_cycles = 0
        self.keep_history = False  # backtest: jangan hapus sinyal lama dari state

    def save(self) -> None:
        lc.save_state(self.state, self.state_path)

    def _fetch(self, interval: str, size: int, ttl: int = 0) -> pd.DataFrame | None:
        return self.data.fetch(self.s.instrument.symbol, interval, size, cache_ttl=ttl, min_bars=self.s.data.min_bars)

    def _lifecycle(self, now: datetime, m5: pd.DataFrame | None) -> None:
        if not lc.open_signals(self.state):
            return
        if m5 is None:
            m5 = self._fetch("5min", self.s.data.outputsize_m5)
        if m5 is None:
            log.warning("Data M5 tidak tersedia; evaluasi sinyal aktif ditunda.")
            return
        closed, live = split_closed_live(m5, 5, now)
        events = lc.evaluate_signals(self.state, closed, live, now, self.s, prune_state=not self.keep_history)
        for ev in events:
            self.sender.send(msg.lifecycle_message(ev, now, self.s.instrument.digits))
        if events:
            self.save()

    def _maybe_recap(self, now: datetime) -> None:
        day = recap_day_due(now)
        if not day or self.state.get("last_recap_day") == day:
            return
        if self.sender.send(msg.recap_message(lc.daily_stats(self.state, day), now)):
            self.state["last_recap_day"] = day
            self.save()

    def cycle(self, now: datetime | None = None) -> int:
        """Satu siklus; mengembalikan interval tidur (detik) yang disarankan."""
        now = ensure_utc(now)
        rt, d = self.s.runtime, self.s.data

        if is_market_closed(now) or is_rollover_break(now):
            self._lifecycle(now, None)
            self._maybe_recap(now)
            if is_market_closed(now) and self.state.get("market_status") != "CLOSED":
                self.state["market_status"] = "CLOSED"
                self.save()
            return rt.idle_interval_seconds
        self.state["market_status"] = "OPEN"

        in_session = in_hours(now, self.s.session.signal_hours_ny)
        need_scan = in_session or in_hours(
            now - pd.Timedelta(minutes=5 * self.s.execution.validity_bars), self.s.session.signal_hours_ny
        )
        m5 = self._fetch("5min", d.outputsize_m5) if (need_scan or lc.open_signals(self.state)) else None
        self._lifecycle(now, m5)

        if need_scan and m5 is None:
            log.warning("Data M5 tidak tersedia di jam sesi; scan dilewati.")
        if need_scan and m5 is not None:
            m15 = self._fetch("15min", d.outputsize_m15, d.cache_ttl_m15)
            h1 = self._fetch("1h", d.outputsize_h1, d.cache_ttl_h1)
            if m15 is None or h1 is None:
                log.warning("Data M15/H1 tidak tersedia; scan dilewati.")
            else:
                self._scan_and_send(now, m5, m15, h1)

        self.save()
        busy = need_scan or bool(lc.open_signals(self.state))
        return rt.active_interval_seconds if busy else rt.idle_interval_seconds

    def _scan_and_send(self, now: datetime, m5: pd.DataFrame, m15: pd.DataFrame, h1: pd.DataFrame) -> None:
        result = scan(m5, m15, h1, self.s, now)
        merge_tol = self.s.levels.merge_tol_atr_h1 * result.atr_h1
        for sig in result.signals:
            verdict = lc.can_send(self.state, sig, self.s, merge_tol)  # dihitung ulang tiap sinyal (risiko #22)
            if verdict == "already_sent":
                continue
            if verdict != "ok":
                result.funnel[f"{sig.setup.side}_{sig.setup.conf_ts:%Y%m%d%H%M}"] = verdict
                continue
            if self.sender.send(msg.signal_message(sig, now, self.s.instrument.digits, self.s.instrument.pip)):
                lc.register_signal(self.state, sig, now, self.s)
                self.save()  # simpan segera (risiko #23)
                log.info("Sinyal terkirim: %s (%s)", sig.id, sig.setup.kind)
            else:
                log.warning("Sinyal gagal terkirim; divalidasi ulang di siklus berikutnya: %s", sig.id)
        lc.record_funnel(self.state, now, result.funnel)
        self.scan_cycles += 1
        if self.scan_cycles % self.s.runtime.funnel_log_every_cycles == 0:
            counts = Counter(self.state["funnel"].get(trading_day(now).isoformat(), {}).values())
            trend = result.trend.direction if result.trend else "-"
            log.info("[FUNNEL] trend H1=%s | %s", trend, ", ".join(f"{k}={v}" for k, v in counts.most_common()) or "-")
