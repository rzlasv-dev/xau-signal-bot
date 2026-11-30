"""
Satu siklus kerja bot (dipakai mode relay GitHub Actions, daemon Termux/VPS, dan `once`):
pasar tutup/rollover -> data -> scan -> lifecycle -> refine M5 -> sinyal baru -> dashboard/rekap -> simpan state.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Protocol

import pandas as pd

from xaubot.config import Settings
from xaubot.data.indicators import split_closed_live
from xaubot.execution import lifecycle as lc
from xaubot.market.clock import (
    WIB_TZ,
    ensure_utc,
    in_dashboard_window,
    is_market_closed,
    is_rollover_break,
    killzone,
    recap_day_due,
    trading_day,
)
from xaubot.notify import messages as msg
from xaubot.strategy.m5 import refine_m5
from xaubot.strategy.pipeline import ScanResult, scan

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
        self.cycles_in_kz = 0
        self.manual_start = False

    # ------------------------------------------------------------ util
    def save(self) -> None:
        lc.save_state(self.state, self.state_path)

    def _fetch(self, interval: str, size: int, ttl: int = 0, min_bars: int = 20) -> pd.DataFrame | None:
        return self.data.fetch(self.s.instrument.symbol, interval, size, cache_ttl=ttl, min_bars=min_bars)

    def _scan(self, now: datetime) -> tuple[ScanResult | None, pd.DataFrame | None]:
        d = self.s.data
        df15 = self._fetch("15min", d.outputsize_15m, min_bars=120)
        if df15 is None:
            return None, None
        df4h = self._fetch("4h", d.outputsize_4h, ttl=d.cache_ttl_4h)
        df1d = self._fetch("1day", d.outputsize_1d, ttl=d.cache_ttl_1d, min_bars=5)
        return scan(df15, self.s, now, df4h=df4h, df1d=df1d), df15

    def _evaluate_lifecycle(self, now: datetime, df15: pd.DataFrame | None, bias_4h: str | None) -> pd.DataFrame | None:
        """Evaluasi sinyal terbuka memakai bar M5 (lebih presisi) atau fallback 15M."""
        if not lc.has_open_signals(self.state):
            return None
        df5 = self._fetch("5min", self.s.data.outputsize_5m, min_bars=30)
        if df5 is not None:
            closed, live = split_closed_live(df5, 5, now)
            tf = 5
        elif df15 is not None:
            closed, live = split_closed_live(df15, 15, now)
            tf = 15
        else:
            return None
        events = lc.evaluate_signals(self.state, closed, live, tf, now, self.s, bias_4h=bias_4h)
        for ev in events:
            self.sender.send(msg.lifecycle_message(ev, now, self.s.instrument.digits))
        return df5

    def _maybe_recap(self, now: datetime) -> None:
        day = recap_day_due(now)
        if not day or self.state.get("last_recap_day") == day:
            return
        stats = lc.daily_stats(self.state, day)
        if self.sender.send(msg.recap_message(stats, now)):
            self.state["last_recap_day"] = day
            self.save()
            log.info("Rekap harian terkirim untuk %s.", day)

    # ------------------------------------------------------------ siklus
    def cycle(self, now: datetime | None = None) -> int:
        """Menjalankan satu siklus. Mengembalikan interval tidur (detik) yang disarankan."""
        now = ensure_utc(now)
        rt = self.s.runtime
        digits = self.s.instrument.digits

        if is_market_closed(now):
            if self.state.get("market_status") != "CLOSED":
                result, df15 = self._scan(now)
                bias = result.context.bias_4h if result and result.context else None
                self._evaluate_lifecycle(now, df15, bias)
                self._maybe_recap(now)
                kz = killzone(now, self.s.sessions)
                self.sender.send(
                    msg.dashboard_message(
                        result.context if result else None,
                        kz,
                        now,
                        self.state,
                        "Pasar tutup akhir pekan. Bot siaga hingga pembukaan Senin ~06:00 WIB.",
                        title="⏸️ <b>PASAR XAU/USD TUTUP</b>",
                        digits=digits,
                    )
                )
                self.state["market_status"] = "CLOSED"
                self.save()
            return rt.idle_interval_seconds

        if is_rollover_break(now):
            if lc.has_open_signals(self.state):
                result, df15 = self._scan(now)
                bias = result.context.bias_4h if result and result.context else None
                self._evaluate_lifecycle(now, df15, bias)
            self._maybe_recap(now)
            self.save()
            return rt.idle_interval_seconds

        reopened = self.state.get("market_status") == "CLOSED"
        kz = killzone(now, self.s.sessions)
        result, df15 = self._scan(now)
        if result is None:
            log.warning("Data 15M tidak tersedia, siklus dilewati.")
            return rt.active_interval_seconds if kz.active else rt.idle_interval_seconds
        ctx = result.context

        df5 = self._evaluate_lifecycle(now, df15, ctx.bias_4h if ctx else None)

        # Refine M5 untuk limit yang belum terisi
        if self.s.m5.refine and df5 is not None:
            for rec in self.state["signals"].values():
                if rec["status"] != "PENDING" or rec.get("refine_sent"):
                    continue
                ref = refine_m5(rec, df5, self.s, now)
                if ref and self.sender.send(msg.refine_message(ref, rec["direction"], now, digits)):
                    rec["refine_sent"] = True

        # Sinyal baru hanya di killzone
        if kz.active:
            lc.record_funnel(self.state, now, result.funnel)
            self.cycles_in_kz += 1
            if self.cycles_in_kz % rt.funnel_log_every_cycles == 0:
                counts = lc.funnel_counts(self.state, trading_day(now).isoformat())
                log.info("[FUNNEL] %s", ", ".join(f"{k}={v}" for k, v in counts.most_common()) or "kosong")
            for setup in result.setups:
                if lc.already_sent(self.state, setup):
                    continue
                if self.sender.send(msg.signal_message(setup, kz, now, digits, self.s.instrument.pip)):
                    lc.register_signal(self.state, setup, now, kz.label, self.s, kz.name)
                    log.info("Sinyal terkirim: %s grade %s (%d)", setup.id, setup.grade, setup.score)
                else:
                    log.warning("Sinyal gagal terkirim, dicoba lagi siklus berikutnya: %s", setup.id)

        # Dashboard: pembukaan pasar (1x) atau rutin tiap N jam di jendela WIB
        wib = now.astimezone(WIB_TZ)
        block = f"{wib.date()}_{wib.hour // self.s.sessions.dashboard_every_hours}"
        if reopened:
            if self.sender.send(
                msg.dashboard_message(
                    ctx, kz, now, self.state, result.note, title="🔔 <b>PASAR XAU/USD BUKA</b>", digits=digits
                )
            ):
                self.state["last_dashboard_block"] = block
        elif self.manual_start:
            if self.sender.send(
                msg.dashboard_message(
                    ctx, kz, now, self.state, result.note, title="🟢 <b>BOT XAU/USD AKTIF</b>", digits=digits
                )
            ):
                self.state["last_dashboard_block"] = block
        elif in_dashboard_window(now, self.s.sessions) and self.state.get("last_dashboard_block") != block:
            if self.sender.send(msg.dashboard_message(ctx, kz, now, self.state, result.note, digits=digits)):
                self.state["last_dashboard_block"] = block
        self.manual_start = False
        self.state["market_status"] = "OPEN"
        self.save()

        busy = kz.active or lc.has_open_signals(self.state)
        return rt.active_interval_seconds if busy else rt.idle_interval_seconds
