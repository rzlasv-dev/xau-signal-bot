"""Loader settings.toml -> dataclass Settings (frozen). Kunci tak dikenal & nilai tidak masuk akal ditolak."""

from __future__ import annotations

import dataclasses
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_SETTINGS_PATH = Path(__file__).with_name("settings.toml")


@dataclass(frozen=True)
class Instrument:
    symbol: str = "XAU/USD"
    digits: int = 2
    pip: float = 0.1


@dataclass(frozen=True)
class Costs:
    spread: float = 0.25
    slippage: float = 0.05


@dataclass(frozen=True)
class Session:
    signal_hours_ny: tuple[int, int] = (2, 11)


@dataclass(frozen=True)
class Data:
    outputsize_m5: int = 300
    outputsize_m15: int = 300
    outputsize_h1: int = 300
    cache_ttl_m15: int = 600
    cache_ttl_h1: int = 900
    min_api_gap_seconds: float = 1.0
    atr_period: int = 14
    min_bars: int = 50


@dataclass(frozen=True)
class Trend:
    swing_left: int = 2
    swing_right: int = 2
    min_swing_atr_h1: float = 0.5


@dataclass(frozen=True)
class Levels:
    h1_lookback_bars: int = 240
    h1_swing_left: int = 2
    h1_swing_right: int = 2
    h1_min_touches: int = 2
    h1_touch_tol_atr_h1: float = 0.25
    h1_touch_gap_bars: int = 3
    m15_lookback_bars: int = 192
    m15_swing_left: int = 2
    m15_swing_right: int = 2
    merge_tol_atr_h1: float = 0.25
    zone_max_width_atr_h1: float = 0.5


@dataclass(frozen=True)
class Patterns:
    min_range_atr_m5: float = 0.5
    pin_wick_body_ratio: float = 2.0
    pin_wick_min_range: float = 0.5
    pin_opposite_max_range: float = 0.25
    engulf_prev_min_body_atr_m5: float = 0.05


@dataclass(frozen=True)
class Setups:
    touch_tol_atr_m5: float = 0.2
    max_pierce_atr_m5: float = 1.0
    breakout_lookback_bars: int = 24
    breakout_min_close_atr_m5: float = 0.1
    pullback_min_retrace: float = 0.382


@dataclass(frozen=True)
class Execution:
    entry_buffer_atr_m5: float = 0.0
    sl_buffer_atr_m5: float = 0.1
    min_sl_atr_m5: float = 0.5
    min_sl_usd: float = 1.5
    max_sl_atr_m5: float = 4.0
    min_rr_tp1: float = 1.5
    obstacle_rr: float = 1.0
    fallback_rr_tp1: float = 2.0
    fallback_rr_tp2: float = 3.0
    validity_bars: int = 6
    max_open_signals: int = 2


@dataclass(frozen=True)
class Lifecycle:
    journal_days: int = 14
    max_saved_ids: int = 300


@dataclass(frozen=True)
class Runtime:
    relay_max_minutes: int = 330
    active_interval_seconds: int = 300
    idle_interval_seconds: int = 900
    funnel_log_every_cycles: int = 12
    state_file: str = "state.json"


@dataclass(frozen=True)
class Settings:
    instrument: Instrument = field(default_factory=Instrument)
    costs: Costs = field(default_factory=Costs)
    session: Session = field(default_factory=Session)
    data: Data = field(default_factory=Data)
    trend: Trend = field(default_factory=Trend)
    levels: Levels = field(default_factory=Levels)
    patterns: Patterns = field(default_factory=Patterns)
    setups: Setups = field(default_factory=Setups)
    execution: Execution = field(default_factory=Execution)
    lifecycle: Lifecycle = field(default_factory=Lifecycle)
    runtime: Runtime = field(default_factory=Runtime)


def _convert(value, default, where: str):
    """Menyamakan tipe nilai TOML dengan tipe default (list -> tuple, int -> float)."""
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ValueError(f"{where} harus true/false")
        return value
    if isinstance(default, float):
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"{where} harus angka")
        return float(value)
    if isinstance(default, int):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{where} harus bilangan bulat")
        return value
    if isinstance(default, tuple):
        if not isinstance(value, list):
            raise ValueError(f"{where} harus list")
        return tuple(value)
    if isinstance(default, str):
        if not isinstance(value, str):
            raise ValueError(f"{where} harus teks")
        return value
    return value


def _section(cls, raw: dict, name: str):
    defaults = cls()
    known = {f.name for f in dataclasses.fields(cls)}
    unknown = set(raw) - known
    if unknown:
        raise ValueError(f"Kunci tidak dikenal di [{name}]: {sorted(unknown)}")
    return cls(**{k: _convert(v, getattr(defaults, k), f"[{name}].{k}") for k, v in raw.items()})


def _env_float(name: str) -> float | None:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"Environment {name} harus angka, didapat {raw!r}") from exc


def validate(s: Settings) -> None:
    errors = []
    if s.costs.spread < 0 or s.costs.slippage < 0:
        errors.append("spread/slippage tidak boleh negatif")
    start, end = s.session.signal_hours_ny
    if not (0 <= start < 24 and 0 < end <= 24 and start != end):
        errors.append("session.signal_hours_ny tidak valid")
    if s.execution.min_sl_atr_m5 >= s.execution.max_sl_atr_m5:
        errors.append("min_sl_atr_m5 harus < max_sl_atr_m5")
    if not (0 < s.execution.obstacle_rr <= s.execution.min_rr_tp1 <= s.execution.fallback_rr_tp1):
        errors.append("harus 0 < obstacle_rr <= min_rr_tp1 <= fallback_rr_tp1")
    if s.execution.fallback_rr_tp2 <= s.execution.fallback_rr_tp1:
        errors.append("fallback_rr_tp2 harus > fallback_rr_tp1")
    if s.execution.validity_bars < 1 or s.execution.max_open_signals < 1:
        errors.append("validity_bars & max_open_signals minimal 1")
    if s.levels.zone_max_width_atr_h1 < s.levels.merge_tol_atr_h1:
        errors.append("zone_max_width_atr_h1 harus >= merge_tol_atr_h1")
    if not (0 < s.setups.pullback_min_retrace < 1):
        errors.append("pullback_min_retrace harus di antara 0 dan 1")
    if s.data.min_bars < s.data.atr_period + 5:
        errors.append("min_bars terlalu kecil untuk ATR")
    if errors:
        raise ValueError("Settings tidak valid: " + "; ".join(errors))


def load_settings(path: str | Path | None = None, apply_env: bool = True) -> Settings:
    with open(Path(path) if path else DEFAULT_SETTINGS_PATH, "rb") as fh:
        raw = tomllib.load(fh)
    names = {f.name: type(getattr(Settings(), f.name)) for f in dataclasses.fields(Settings)}
    unknown = set(raw) - set(names)
    if unknown:
        raise ValueError(f"Section tidak dikenal: {sorted(unknown)}")
    s = Settings(**{name: _section(cls, raw.get(name, {}), name) for name, cls in names.items()})
    if apply_env:
        spread, slippage = _env_float("SPREAD_USD"), _env_float("SLIPPAGE_USD")
        if spread is not None:
            s = override(s, "costs", spread=spread)
        if slippage is not None:
            s = override(s, "costs", slippage=slippage)
    validate(s)
    return s


def override(s: Settings, section: str, **values) -> Settings:
    """Salinan Settings dengan beberapa nilai diganti (untuk tes/backtest). Divalidasi ulang."""
    new = dataclasses.replace(s, **{section: dataclasses.replace(getattr(s, section), **values)})
    validate(new)
    return new
