"""Waktu: zona NY (DST otomatis) & WIB, hari trading (rollover 17:00 NY), jam pasar spot gold, jam sinyal."""

from __future__ import annotations

import time
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

NY_TZ = ZoneInfo("America/New_York")
WIB_TZ = ZoneInfo("Asia/Jakarta")
ROLLOVER_HOUR_NY = 17
REOPEN_HOUR_NY = 18  # spot gold buka lagi Minggu 18:00 NY


def ensure_utc(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now.astimezone(UTC)


def to_ny(now: datetime | None = None) -> datetime:
    return ensure_utc(now).astimezone(NY_TZ)


def trading_day(now: datetime | None = None) -> date:
    """Tanggal hari trading. Mulai 17:00 NY: Senin 17:00 NY s.d. Selasa 16:59 NY = hari trading Selasa."""
    ny = to_ny(now)
    return (ny + timedelta(days=1)).date() if ny.hour >= ROLLOVER_HOUR_NY else ny.date()


def trading_day_start_utc(now: datetime | None = None) -> datetime:
    ny = to_ny(now)
    d = ny.date() if ny.hour >= ROLLOVER_HOUR_NY else ny.date() - timedelta(days=1)
    return datetime(d.year, d.month, d.day, ROLLOVER_HOUR_NY, tzinfo=NY_TZ).astimezone(UTC)


def trading_week_key(now: datetime | None = None) -> tuple[int, int]:
    """(tahun ISO, minggu ISO) dari hari trading — candle Minggu malam masuk minggu baru."""
    iso = trading_day(now).isocalendar()
    return int(iso[0]), int(iso[1])


def is_market_closed(now: datetime | None = None) -> bool:
    """Tutup Jumat 17:00 NY s.d. Minggu 18:00 NY."""
    ny = to_ny(now)
    wd, hour = ny.weekday(), ny.hour
    return wd == 5 or (wd == 4 and hour >= ROLLOVER_HOUR_NY) or (wd == 6 and hour < REOPEN_HOUR_NY)


def is_rollover_break(now: datetime | None = None) -> bool:
    """Jeda harian 17:00–17:59 NY (Senin–Kamis)."""
    ny = to_ny(now)
    return ny.weekday() in (0, 1, 2, 3) and ny.hour == ROLLOVER_HOUR_NY


def recap_day_due(now: datetime | None = None) -> str | None:
    """Hari trading yang baru selesai saat jeda rollover (Senin–Kamis) atau penutupan Jumat; selain itu None."""
    ny = to_ny(now)
    if (ny.weekday() in (0, 1, 2, 3) and ny.hour == ROLLOVER_HOUR_NY) or (
        ny.weekday() == 4 and ny.hour >= ROLLOVER_HOUR_NY
    ):
        return ny.date().isoformat()
    return None


def minutes_until_open(now: datetime | None = None) -> float:
    """Menit sampai pasar buka (Minggu 18:00 NY); 0 bila sedang buka."""
    if not is_market_closed(now):
        return 0.0
    ny = to_ny(now)
    sunday = (ny + timedelta(days=(6 - ny.weekday()) % 7)).date()
    opening = datetime(sunday.year, sunday.month, sunday.day, REOPEN_HOUR_NY, tzinfo=NY_TZ)
    return (opening - ny).total_seconds() / 60.0


def in_hours(ts: datetime, hours_ny: tuple[int, int]) -> bool:
    """True bila jam NY dari `ts` ada di [mulai, selesai)."""
    hour = to_ny(ts).hour
    start, end = hours_ny
    return start <= hour < end if start < end else (hour >= start or hour < end)


def fmt_wib(now: datetime | None = None) -> str:
    return ensure_utc(now).astimezone(WIB_TZ).strftime("%d %b %H:%M WIB")


def aligned_sleep_seconds(interval: int, max_remaining: float, offset: int = 20) -> float:
    """Tidur sampai slot interval berikutnya + offset (memberi waktu API menerbitkan candle baru)."""
    now_ts = time.time()
    next_slot = (int(now_ts) // interval + 1) * interval + offset
    return max(5.0, min(next_slot - now_ts, max_remaining))
