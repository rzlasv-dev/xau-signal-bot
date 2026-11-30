"""Loader konfigurasi: settings.toml -> dataclass Settings (frozen, bertipe)."""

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
class Sessions:
    london_kz: tuple[int, int] = (2, 5)
    ny_kz: tuple[int, int] = (7, 11)
    asia_kz_enabled: bool = False
    asia_kz: tuple[int, int] = (20, 23)
    silver_bullet: tuple[tuple[int, int], ...] = ((3, 4), (10, 11))
    dashboard_wib: tuple[int, int] = (19, 4)
    dashboard_every_hours: int = 3


@dataclass(frozen=True)
class Data:
    outputsize_15m: int = 500
    outputsize_5m: int = 150
    outputsize_4h: int = 120
    outputsize_1d: int = 40
    cache_ttl_4h: int = 900
    cache_ttl_1d: int = 14400
    min_api_gap_seconds: float = 1.0
    atr_period: int = 14


@dataclass(frozen=True)
class Structure:
    swing_left: int = 2
    swing_right: int = 2
    min_leg_atr: float = 1.0
    bos_buffer_atr: float = 0.05
    eq_tolerance_atr: float = 0.18


@dataclass(frozen=True)
class Strategy:
    scan_bars: int = 24
    origin_window: int = 3
    reclaim_bars: int = 3
    max_fvg_from_origin: int = 6
    disp_body_atr: float = 0.70
    disp_body_ratio: float = 0.55
    disp_alt_range_atr: float = 1.20
    disp_alt_body_ratio: float = 0.50
    disp_max_range_atr: float = 3.20
    min_fvg_atr: float = 0.15
    shift_window: int = 4
    max_setup_age_bars: int = 12
    allow_bos_continuation: bool = True


@dataclass(frozen=True)
class Risk:
    sl_buffer_atr: float = 0.30
    min_sl_atr: float = 0.40
    max_sl_atr: float = 3.00
    min_rr_tp1: float = 1.5
    min_rr_tp2: float = 2.5
    retest_drift_atr: float = 0.8


@dataclass(frozen=True)
class Scoring:
    htf_4h_aligned: int = 20
    htf_4h_counter: int = -15
    bias_1h_aligned: int = 10
    pd_zone_correct: int = 10
    session_pool_sweep: int = 15
    ote_overlap: int = 15
    extreme_overlap: int = 10
    order_block: int = 10
    htf_pd_array: int = 10
    silver_bullet: int = 5
    strong_displacement: int = 5
    strong_displacement_atr: float = 1.5
    obstacle_before_tp1: int = -10


@dataclass(frozen=True)
class Grades:
    a_plus: int = 75
    a: int = 60
    b: int = 45
    min_grade: str = "B"


@dataclass(frozen=True)
class Lifecycle:
    signal_ttl_minutes: int = 240
    cancel_on_4h_flip: bool = True
    journal_days: int = 14
    max_saved_ids: int = 300


@dataclass(frozen=True)
class M5:
    refine: bool = True
    disp_body_atr: float = 0.80
    disp_body_ratio: float = 0.55
    min_fvg_atr: float = 0.15
    sl_buffer_atr: float = 0.25
    max_fvg_age_bars: int = 6
    min_rr_tp1: float = 1.5


@dataclass(frozen=True)
class Runtime:
    relay_max_minutes: int = 330
    active_interval_seconds: int = 300
    idle_interval_seconds: int = 900
    funnel_log_every_cycles: int = 6
    state_file: str = "state.json"


@dataclass(frozen=True)
class Settings:
    instrument: Instrument = field(default_factory=Instrument)
    costs: Costs = field(default_factory=Costs)
    sessions: Sessions = field(default_factory=Sessions)
    data: Data = field(default_factory=Data)
    structure: Structure = field(default_factory=Structure)
    strategy: Strategy = field(default_factory=Strategy)
    risk: Risk = field(default_factory=Risk)
    scoring: Scoring = field(default_factory=Scoring)
    grades: Grades = field(default_factory=Grades)
    lifecycle: Lifecycle = field(default_factory=Lifecycle)
    m5: M5 = field(default_factory=M5)
    runtime: Runtime = field(default_factory=Runtime)


VALID_GRADES = ("A+", "A", "B")


def _to_tuple(value):
    if isinstance(value, list):
        return tuple(_to_tuple(v) for v in value)
    return value


def _build_section(cls, raw: dict, section: str):
    known = {f.name: f for f in dataclasses.fields(cls)}
    unknown = set(raw) - set(known)
    if unknown:
        raise ValueError(f"Kunci tidak dikenal di [{section}]: {sorted(unknown)}")
    kwargs = {}
    for name, value in raw.items():
        default = getattr(cls(), name)
        value = _to_tuple(value)
        if isinstance(default, bool):
            if not isinstance(value, bool):
                raise ValueError(f"[{section}].{name} harus boolean")
        elif isinstance(default, float) and isinstance(value, int):
            value = float(value)
        kwargs[name] = value
    return cls(**kwargs)


def _env_float(name: str) -> float | None:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def load_settings(path: str | Path | None = None, apply_env: bool = True) -> Settings:
    """Membaca settings.toml (default bawaan paket) dan menerapkan override environment."""
    cfg_path = Path(path) if path else DEFAULT_SETTINGS_PATH
    with open(cfg_path, "rb") as fh:
        raw = tomllib.load(fh)

    known_sections = {f.name: f.type for f in dataclasses.fields(Settings)}
    unknown = set(raw) - set(known_sections)
    if unknown:
        raise ValueError(f"Section tidak dikenal di settings: {sorted(unknown)}")

    defaults = Settings()
    sections = {}
    for f in dataclasses.fields(Settings):
        section_cls = type(getattr(defaults, f.name))
        sections[f.name] = _build_section(section_cls, raw.get(f.name, {}), f.name)
    settings = Settings(**sections)

    if apply_env:
        spread = _env_float("SPREAD_USD")
        slippage = _env_float("SLIPPAGE_USD")
        if spread is not None or slippage is not None:
            settings = dataclasses.replace(
                settings,
                costs=dataclasses.replace(
                    settings.costs,
                    spread=settings.costs.spread if spread is None else spread,
                    slippage=settings.costs.slippage if slippage is None else slippage,
                ),
            )
        min_grade = (os.getenv("MIN_GRADE") or "").strip().upper()
        if min_grade:
            settings = dataclasses.replace(settings, grades=dataclasses.replace(settings.grades, min_grade=min_grade))

    validate_settings(settings)
    return settings


def validate_settings(settings: Settings) -> None:
    if settings.grades.min_grade not in VALID_GRADES:
        raise ValueError(f"min_grade harus salah satu {VALID_GRADES}")
    if not (settings.grades.a_plus > settings.grades.a > settings.grades.b):
        raise ValueError("Ambang grade harus a_plus > a > b")
    if settings.risk.min_sl_atr >= settings.risk.max_sl_atr:
        raise ValueError("risk.min_sl_atr harus < risk.max_sl_atr")
    if settings.costs.spread < 0 or settings.costs.slippage < 0:
        raise ValueError("Biaya broker tidak boleh negatif")


def override(settings: Settings, section: str, **values) -> Settings:
    """Membuat salinan Settings dengan beberapa nilai section diganti (untuk tes/backtest)."""
    current = getattr(settings, section)
    return dataclasses.replace(settings, **{section: dataclasses.replace(current, **values)})
