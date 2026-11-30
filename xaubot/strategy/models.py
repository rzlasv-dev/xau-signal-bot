"""Model data strategi."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from xaubot.analysis.levels import Zone
from xaubot.analysis.patterns import BUY, Formation
from xaubot.analysis.trend import TrendState

BREAKOUT_RETEST, PULLBACK, REJECTION = "BREAKOUT_RETEST", "PULLBACK", "REJECTION"
SETUP_PRIORITY = (BREAKOUT_RETEST, PULLBACK, REJECTION)  # risiko #14

SETUP_TEXT = {
    BREAKOUT_RETEST: "Breakout + retest",
    PULLBACK: "Pullback searah trend",
    REJECTION: "Rejection di level",
}


@dataclass(frozen=True)
class SetupCandidate:
    kind: str
    formation: Formation
    zone: Zone
    trend: TrendState
    conf_ts: pd.Timestamp  # waktu open candle konfirmasi

    @property
    def side(self) -> str:
        return self.formation.side

    @property
    def is_buy(self) -> bool:
        return self.formation.side == BUY

    @property
    def conf_close(self) -> pd.Timestamp:
        return self.conf_ts + pd.Timedelta(minutes=5)


@dataclass(frozen=True)
class Plan:
    entry: float  # harga stop order (BUY: harga ASK, SELL: harga BID)
    sl: float  # BUY: dinilai di BID, SELL: dinilai di ASK
    tp1: float
    tp2: float
    tp1_label: str
    tp2_label: str
    valid_until: pd.Timestamp  # stop order batal bila belum terpicu sampai waktu ini

    @property
    def risk(self) -> float:
        return abs(self.entry - self.sl)

    @property
    def rr1(self) -> float:
        return abs(self.tp1 - self.entry) / self.risk

    @property
    def rr2(self) -> float:
        return abs(self.tp2 - self.entry) / self.risk


@dataclass(frozen=True)
class Signal:
    setup: SetupCandidate
    plan: Plan

    @property
    def id(self) -> str:
        return f"XAU_{self.setup.side}_{self.setup.conf_ts:%Y%m%d_%H%M}"
