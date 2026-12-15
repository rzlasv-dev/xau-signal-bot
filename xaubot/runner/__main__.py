"""
Cara menjalankan:
  python -m xaubot.runner --mode relay    # GitHub Actions: jalan 5,5 jam lalu keluar (workflow memicu run berikutnya)
  python -m xaubot.runner --mode daemon   # Termux / VPS: jalan terus
  python -m xaubot.runner --mode once     # satu siklus (uji koneksi)
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import threading
import time

from xaubot.clock import aligned_sleep_seconds, is_market_closed, minutes_until_open
from xaubot.config import load_settings
from xaubot.data import TwelveData, http_session, redact
from xaubot.engine import Engine
from xaubot.telegram import Telegram

log = logging.getLogger("xaubot")
PARK_MARKER = "relay_parked"  # dibaca workflow: jangan relay, tunggu cron Minggu malam
PARK_MIN_MINUTES_TO_OPEN = 120


def build_engine(settings_path: str | None = None) -> Engine:
    s = load_settings(settings_path)
    session = http_session()
    data = TwelveData(session=session, min_gap_seconds=s.data.min_api_gap_seconds, atr_period=s.data.atr_period)
    return Engine(s, data, Telegram(session=session), state_path=os.getenv("STATE_FILE") or s.runtime.state_file)


def run(mode: str, settings_path: str | None = None) -> int:
    engine = build_engine(settings_path)
    stop = threading.Event()

    def _shutdown(signum, _frame):
        log.info("Sinyal %s diterima, simpan state lalu berhenti.", signum)
        stop.set()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)
    started = time.monotonic()
    max_runtime = engine.s.runtime.relay_max_minutes * 60 if mode == "relay" else float("inf")
    failures = 0
    log.info("XAU/USD trend pullback bot mulai (mode=%s).", mode)

    while not stop.is_set():
        try:
            interval = engine.cycle()
            failures = 0
        except Exception as exc:  # satu siklus gagal tidak boleh mematikan bot
            failures += 1
            interval = min(900, 60 * failures)
            log.exception("Siklus gagal (%d kali berturut-turut): %s", failures, redact(exc))
        if mode == "once":
            break
        # Relay: parkir saat akhir pekan (hemat menit Actions); cron Minggu malam menyalakan lagi
        if mode == "relay" and is_market_closed() and minutes_until_open() > PARK_MIN_MINUTES_TO_OPEN:
            with open(PARK_MARKER, "w", encoding="utf-8") as fh:
                fh.write("weekend")
            log.info("Pasar tutup akhir pekan: runner parkir sampai cron pembukaan.")
            break
        remaining = max_runtime - (time.monotonic() - started)
        if remaining <= 0:
            break
        stop.wait(aligned_sleep_seconds(interval, remaining))

    engine.save()
    log.info("Bot berhenti normal.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="XAU/USD signal bot")
    parser.add_argument("--mode", choices=["relay", "daemon", "once"], default="once")
    parser.add_argument("--settings", default=None, help="Path settings.toml lain")
    args = parser.parse_args()
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return run(args.mode, args.settings)


if __name__ == "__main__":
    raise SystemExit(main())
