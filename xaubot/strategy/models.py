"""Model data strategi (bertipe, bukan dict bebas)."""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

BUY = "BULLISH"
SELL = "BEARISH"

# Alasan penolakan kandidat (funnel). Urutan = tahap pipeline.
REJECT_REASONS = (
    "no_displacement",  # tahap 2: tidak ada candle displacement setelah event
    "fvg_too_small",  # tahap 2: displacement ada tapi FVG terlalu kecil
    "no_shift",  # tahap 3: tidak ada close menembus CISD/MSS
    "stale",  # setup lebih tua dari max_setup_age_bars
    "invalidated",  # FVG ditembus close / ekstrem sweep tersentuh lagi
    "missed",  # harga sudah retest lalu lari > retest_drift_atr
    "sl_size",  # jarak SL di luar rentang [min_sl_atr, max_sl_atr]
    "front_run",  # TP1 sudah tersentuh sebelum sinyal
    "low_score",  # skor konfluensi di bawah min_grade
)


@dataclass(frozen=True)
class Candidate:
    """Kandidat yang lolos tahap wajib 1–3 (event likuiditas, displacement+FVG, structure shift)."""

    direction: str
    event: str  # "SWEEP" / "BOS"
    origin_idx: int
    origin_ts: pd.Timestamp
    origin_ext: float  # ekstrem sweep (low untuk BUY, high untuk SELL)
    swept: tuple[str, ...]  # nama pool yang disapu
    c2_idx: int  # candle displacement
    c2_ts: pd.Timestamp
    c3_idx: int
    c3_ts: pd.Timestamp
    fvg_bot: float
    fvg_top: float
    disp_range_atr: float
    shift: str  # "CISD" / "MSS" / "BOS"

    @property
    def is_buy(self) -> bool:
        return self.direction == BUY

    @property
    def key(self) -> str:
        return f"{self.direction[:4]}_{self.origin_ts:%Y%m%d%H%M}"

    @property
    def setup_id(self) -> str:
        return f"XAU_{'BUY' if self.is_buy else 'SELL'}_{self.c2_ts:%Y%m%d_%H%M}"


@dataclass(frozen=True)
class Plan:
    entry: float
    sl: float
    tp1: float
    tp2: float
    tp1_label: str
    tp2_label: str
    entry_mode: str  # "LIMIT" / "RETEST" / "IN_ZONE"
    zone_low: float
    zone_high: float
    leg_low: float
    leg_high: float
    ote_overlap: bool
    extreme_overlap: bool
    obstacle: str | None  # nama pool yang menghalangi sebelum TP1

    @property
    def risk(self) -> float:
        return abs(self.entry - self.sl)

    @property
    def rr1(self) -> float:
        return abs(self.tp1 - self.entry) / self.risk if self.risk > 0 else 0.0

    @property
    def rr2(self) -> float:
        return abs(self.tp2 - self.entry) / self.risk if self.risk > 0 else 0.0


@dataclass
class Setup:
    candidate: Candidate
    plan: Plan
    score: int
    grade: str
    breakdown: list[tuple[str, int]] = field(default_factory=list)
    counter_4h: bool = False
    age_bars: int = 0

    @property
    def id(self) -> str:
        return self.candidate.setup_id

    @property
    def origin_key(self) -> str:
        """Satu titik sweep/BOS = maksimal satu sinyal (FVG lain dari leg yang sama tidak dikirim ulang)."""
        return self.candidate.key

    @property
    def direction(self) -> str:
        return self.candidate.direction

    @property
    def created_at(self) -> pd.Timestamp:
        """Waktu FVG terkonfirmasi (close candle c3)."""
        return self.candidate.c3_ts + pd.Timedelta(minutes=15)
