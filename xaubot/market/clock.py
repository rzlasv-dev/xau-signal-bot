"""Utilitas waktu: zona NY (DST-safe) & WIB, hari trading (rollover 17:00 NY), killzone, jam pasar."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from xaubot.config import Sessions

NY_TZ = ZoneInfo("America/New_York")
WIB_TZ = ZoneInfo("Asia/Jakarta")
ROLLOVER_HOUR_NY = 17


def ensure_utc(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now.astimezone(UTC)


def to_ny(now: datetime | None = None) -> datetime:
    return ensure_utc(now).astimezone(NY_TZ)


def trading_day(now: datetime | None = None) -> date:
    """Tanggal hari trading (rollover 17:00 NY). Minggu 18:00 NY = hari trading Senin."""
    ny = to_ny(now)
    if ny.hour >= ROLLOVER_HOUR_NY:
        return (ny + timedelta(days=1)).date()
    return ny.date()


def trading_day_start_utc(now: datetime | None = None) -> datetime:
    """Awal hari trading aktif (17:00 NY sebelumnya) dalam UTC."""
    ny = to_ny(now)
    d = ny.date() if ny.hour >= ROLLOVER_HOUR_NY else ny.date() - timedelta(days=1)
    return datetime(d.year, d.month, d.day, ROLLOVER_HOUR_NY, 0, tzinfo=NY_TZ).astimezone(UTC)


def is_market_closed(now: datetime | None = None) -> bool:
    """Spot gold tutup Jumat 17:00 NY s.d. Minggu 18:00 NY (termasuk jeda pre-open Minggu)."""
    ny = to_ny(now)
    wd, hour = ny.weekday(), ny.hour
    if wd == 5:
        return True
    if wd == 4 and hour >= ROLLOVER_HOUR_NY:
        return True
    if wd == 6 and hour < ROLLOVER_HOUR_NY + 1:
        return True
    return False


def minutes_until_open(now: datetime | None = None) -> float:
    """Menit hingga pasar buka (Minggu 18:00 NY). 0 bila pasar sedang buka."""
    if not is_market_closed(now):
        return 0.0
    ny = to_ny(now)
    days_ahead = (6 - ny.weekday()) % 7
    open_date = (ny + timedelta(days=days_ahead)).date()
    opening = datetime(open_date.year, open_date.month, open_date.day, ROLLOVER_HOUR_NY + 1, 0, tzinfo=NY_TZ)
    if opening <= ny:
        opening += timedelta(days=7)
    return (opening - ny).total_seconds() / 60.0


def is_rollover_break(now: datetime | None = None) -> bool:
    """Jeda rollover harian 17:00–17:59 NY (Senin–Kamis)."""
    ny = to_ny(now)
    return ny.weekday() in (0, 1, 2, 3) and ny.hour == ROLLOVER_HOUR_NY


def recap_day_due(now: datetime | None = None) -> str | None:
    """Hari trading yang baru selesai bila sekarang jeda rollover / penutupan Jumat, selain itu None."""
    ny = to_ny(now)
    if ny.weekday() in (0, 1, 2, 3) and ny.hour == ROLLOVER_HOUR_NY:
        return ny.date().isoformat()
    if ny.weekday() == 4 and ny.hour >= ROLLOVER_HOUR_NY:
        return ny.date().isoformat()
    return None


def _in_window(hour: int, window: tuple[int, int]) -> bool:
    start, end = window
    if start <= end:
        return start <= hour < end
    return hour >= start or hour < end


@dataclass(frozen=True)
class Killzone:
    active: bool
    name: str  # "LONDON" / "NY" / "ASIA" / "OFF"
    kz_id: str | None  # contoh "NY_20261130"
    silver_bullet: bool
    label: str


def killzone(now: datetime | None, sessions: Sessions) -> Killzone:
    ny = to_ny(now)
    hour = ny.hour
    date_str = ny.strftime("%Y%m%d")
    sb = any(_in_window(hour, tuple(w)) for w in sessions.silver_bullet)

    if _in_window(hour, sessions.london_kz):
        name, label = "LONDON", "London Killzone"
    elif _in_window(hour, sessions.ny_kz):
        name, label = "NY", "NY Killzone"
    elif sessions.asia_kz_enabled and _in_window(hour, sessions.asia_kz):
        name, label = "ASIA", "Asia Killzone"
    else:
        return Killzone(False, "OFF", None, False, "Di luar Killzone")

    if sb and name in ("LONDON", "NY"):
        label += " • Silver Bullet"
    else:
        sb = False
    return Killzone(True, name, f"{name}_{date_str}", sb, label)


def in_dashboard_window(now: datetime | None, sessions: Sessions) -> bool:
    return _in_window(ensure_utc(now).astimezone(WIB_TZ).hour, sessions.dashboard_wib)


def aligned_sleep_seconds(interval: int, max_remaining: float, offset: int = 20) -> float:
    """Tidur hingga slot interval berikutnya + offset (agar bar baru sudah tersedia di API)."""
    now_ts = time.time()
    next_slot = (int(now_ts) // interval + 1) * interval + offset
    return max(5.0, min(next_slot - now_ts, max_remaining))


def fmt_wib(now: datetime | None = None) -> str:
    return ensure_utc(now).astimezone(WIB_TZ).strftime("%d %b %H:%M WIB")
