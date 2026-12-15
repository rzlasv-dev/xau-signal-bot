"""
Satu siklus kerja bot (dipakai mode relay, daemon, once, dan backtest):
pasar tutup? -> ambil data -> update status sinyal aktif -> cari setup baru -> kirim -> simpan state.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta
from typing import Protocol

import pandas as pd

from xaubot import messages as msg
from xaubot import state as st
from xaubot.candles import split_closed_live
from xaubot.clock import ensure_utc, in_hours, is_market_closed, is_rollover_break, recap_day_due, trading_day
from xaubot.config import Settings
from xaubot.strategy import scan
from xaubot.trade import step

log = logging.getLogger(__name__)


class DataSource(Protocol):
    def fetch(self, symbol: str, interval: str, outputsize: int, cache_ttl: int = 0, min_bars: int = 20) -> pd.DataFrame | None: ...


class Sender(Protocol):
    def send(self, html_text: str) -> bool: ...


class Engine:
    def __init__(self, settings: Settings, data: DataSource, sender: Sender, state_path: str | None = None, keep_history: bool = False):
        self.s = settings
        self.data = data
        self.sender = sender
        self.state_path = state_path or settings.runtime.state_file
        self.state = st.load(self.state_path)
        self.keep_history = keep_history  # backtest: jangan buang riwayat lama
        self.scan_cycles = 0

    def save(self) -> None:
        st.save(self.state, self.state_path)

    def _fetch(self, interval: str, size: int, ttl: int = 0) -> pd.DataFrame | None:
        return self.data.fetch(self.s.instrument.symbol, interval, size, cache_ttl=ttl, min_bars=self.s.data.min_bars)

    # ------------------------------------------------------------------ status sinyal aktif
    def update_signals(self, now: datetime, m5: pd.DataFrame | None) -> None:
        open_sigs = st.open_signals(self.state)
        if not open_sigs:
            return
        if m5 is None:
            m5 = self._fetch("5min", self.s.data.outputsize_m5)
        if m5 is None:
            log.warning("Data M5 tidak tersedia; update status sinyal ditunda.")
            return
        closed, _ = split_closed_live(m5, 5, now)
        digits = self.s.instrument.digits
        for sig in open_sigs:
            start = pd.Timestamp(sig.sent_at).floor("5min")  # candle saat sinyal dikirim ikut dihitung
            bars = closed[closed["datetime"] >= start]
            if sig.last_bar:
                bars = bars[bars["datetime"] > pd.Timestamp(sig.last_bar)]
            for _, bar in bars.iterrows():
                for event in step(sig, bar, self.s.costs.spread, self.s.costs.slippage):
                    self.sender.send(msg.event_message(sig, event, digits))
                sig.last_bar = pd.Timestamp(bar["datetime"]).isoformat()
                if sig.closed_at:
                    break
            st.put(self.state, sig)

    def _maybe_recap(self, now: datetime) -> None:
        day = recap_day_due(now)
        if not day or self.state.get("last_recap_day") == day:
            return
        if self.sender.send(msg.recap_message(st.daily_stats(self.state, day), now)):
            self.state["last_recap_day"] = day

    # ------------------------------------------------------------------ siklus
    def cycle(self, now: datetime | None = None) -> int:
        """Satu siklus. Mengembalikan saran lama tidur (detik)."""
        now = ensure_utc(now)
        rt, d = self.s.runtime, self.s.data
        if not self.keep_history:
            st.prune(self.state, trading_day(now), self.s.lifecycle.journal_days)

        if is_market_closed(now) or is_rollover_break(now):
            self.update_signals(now, None)
            self._maybe_recap(now)
            if is_market_closed(now):
                self.state["market_status"] = "CLOSED"
            self.save()
            return rt.idle_interval_seconds
        self.state["market_status"] = "OPEN"

        hours = self.s.session.signal_hours_ny
        late = now - timedelta(minutes=5 * self.s.execution.validity_bars)
        need_scan = in_hours(now, hours) or in_hours(late, hours)
        has_open = bool(st.open_signals(self.state))
        m5 = self._fetch("5min", d.outputsize_m5) if (need_scan or has_open) else None
        self.update_signals(now, m5)

        if need_scan:
            h1 = self._fetch("1h", d.outputsize_h1, d.cache_ttl_h1) if m5 is not None else None
            if m5 is None or h1 is None:
                log.warning("Data M5/H1 tidak tersedia; pencarian setup dilewati.")
            else:
                self._scan_and_send(now, m5, h1)

        self.save()
        busy = need_scan or bool(st.open_signals(self.state))
        return rt.active_interval_seconds if busy else rt.idle_interval_seconds

    def _scan_and_send(self, now: datetime, m5: pd.DataFrame, h1: pd.DataFrame) -> None:
        result = scan(m5, h1, self.s, now)
        for sig in result.signals:
            key = pd.Timestamp(sig.conf_ts).strftime("%Y%m%d%H%M")
            if sig.id in self.state["signals"]:
                continue
            if len(st.open_signals(self.state)) >= self.s.execution.max_open_signals:  # dihitung ulang tiap kirim
                result.funnel[key] = "max_open"
                continue
            if self.sender.send(msg.signal_message(sig, self.s.instrument.digits, self.s.instrument.pip)):
                sig.sent_at = now.isoformat()
                st.put(self.state, sig)
                self.save()  # simpan segera supaya tidak terkirim dobel bila bot mati
                log.info("Sinyal terkirim: %s", sig.id)
            else:
                log.warning("Sinyal gagal terkirim, dicoba lagi siklus berikutnya: %s", sig.id)
        day = trading_day(now).isoformat()
        st.record_funnel(self.state, day, result.funnel)
        self.scan_cycles += 1
        if self.scan_cycles % self.s.runtime.funnel_log_every_cycles == 0:
            counts = Counter(self.state["funnel"].get(day, {}).values())
            log.info("[FUNNEL] trend H1=%s | %s", result.trend, ", ".join(f"{k}={v}" for k, v in counts.most_common()) or "-")
