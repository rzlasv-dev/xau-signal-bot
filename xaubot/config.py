"""Memuat settings.toml menjadi dataclass. Kunci asing atau tipe salah langsung ditolak (salah ketik ketahuan)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

DEFAULT_PATH = Path(__file__).with_name("settings.toml")


@dataclass(frozen=True)
class Instrument:
    symbol: str
    digits: int
    pip: float


@dataclass(frozen=True)
class Costs:
    spread: float
    slippage: float


@dataclass(frozen=True)
class Session:
    signal_hours_ny: tuple[int, int]


@dataclass(frozen=True)
class Data:
    outputsize_m5: int
    outputsize_h1: int
    cache_ttl_h1: int
    min_api_gap_seconds: float
    atr_period: int
    min_bars: int


@dataclass(frozen=True)
class Strategy:
    ema_trend_h1: int
    ema_slope_bars_h1: int
    ema_pullback_m5: int
    touch_tol_atr: float
    touch_lookback_bars: int
    min_body_ratio: float
    swing_bars_sl: int


@dataclass(frozen=True)
class Execution:
    sl_buffer_atr: float
    min_sl_atr: float
    max_sl_atr: float
    min_sl_usd: float
    tp1_rr: float
    tp2_rr: float
    validity_bars: int
    max_open_signals: int


@dataclass(frozen=True)
class Lifecycle:
    journal_days: int


@dataclass(frozen=True)
class Runtime:
    relay_max_minutes: int
    active_interval_seconds: int
    idle_interval_seconds: int
    funnel_log_every_cycles: int
    state_file: str


@dataclass(frozen=True)
class Settings:
    instrument: Instrument
    costs: Costs
    session: Session
    data: Data
    strategy: Strategy
    execution: Execution
    lifecycle: Lifecycle
    runtime: Runtime


def _build(cls, section: str, raw: dict):
    expected = {f.name: f for f in fields(cls)}
    unknown = set(raw) - set(expected)
    missing = set(expected) - set(raw)
    if unknown or missing:
        raise ValueError(f"[{section}] kunci asing {sorted(unknown)} / kurang {sorted(missing)}")
    values = {}
    for name, f in expected.items():
        val = raw[name]
        kind = f.type if isinstance(f.type, str) else f.type.__name__
        if kind.startswith("tuple"):
            if not (isinstance(val, list) and len(val) == 2 and all(isinstance(v, int) for v in val)):
                raise ValueError(f"[{section}] {name} harus [angka, angka]")
            val = (val[0], val[1])
        elif kind == "float":
            if isinstance(val, bool) or not isinstance(val, int | float):
                raise ValueError(f"[{section}] {name} harus angka")
            val = float(val)
        elif kind == "int":
            if isinstance(val, bool) or not isinstance(val, int):
                raise ValueError(f"[{section}] {name} harus bilangan bulat")
        elif kind == "str" and not isinstance(val, str):
            raise ValueError(f"[{section}] {name} harus teks")
        values[name] = val
    return cls(**values)


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def load_settings(path: str | os.PathLike | None = None) -> Settings:
    with open(path or DEFAULT_PATH, "rb") as fh:
        raw = tomllib.load(fh)
    sections = {f.name: f.type for f in fields(Settings)}
    unknown = set(raw) - set(sections)
    if unknown:
        raise ValueError(f"Bagian asing di settings: {sorted(unknown)}")
    classes = {
        "instrument": Instrument,
        "costs": Costs,
        "session": Session,
        "data": Data,
        "strategy": Strategy,
        "execution": Execution,
        "lifecycle": Lifecycle,
        "runtime": Runtime,
    }
    built = {name: _build(cls, name, raw.get(name, {})) for name, cls in classes.items()}
    costs = built["costs"]
    built["costs"] = Costs(
        spread=_env_float("SPREAD_USD", costs.spread), slippage=_env_float("SLIPPAGE_USD", costs.slippage)
    )
    return Settings(**built)
