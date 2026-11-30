"""
Rencana trade (DESIGN.md §1.5): stop order menembus candle konfirmasi, SL di balik formasi,
TP dari zona S/R berikutnya. Risiko #8, #20, #21.
"""

from __future__ import annotations

import pandas as pd

from xaubot.analysis.levels import Zone
from xaubot.config import Settings
from xaubot.strategy.models import Plan, SetupCandidate


def plan_trade(setup: SetupCandidate, m5: pd.DataFrame, zones: list[Zone], s: Settings) -> tuple[Plan | None, str]:
    ex = s.execution
    spread = s.costs.spread
    f = setup.formation
    conf = m5.iloc[f.conf_idx]
    atr = float(conf["atr"])

    if setup.is_buy:
        entry = float(conf["high"]) + ex.entry_buffer_atr_m5 * atr + spread  # buy stop dinilai di ASK
        sl = f.low - ex.sl_buffer_atr_m5 * atr
    else:
        entry = float(conf["low"]) - ex.entry_buffer_atr_m5 * atr
        sl = f.high + ex.sl_buffer_atr_m5 * atr + spread  # SL sell tersentuh di ASK
    risk = abs(entry - sl)
    if risk < max(ex.min_sl_atr_m5 * atr, ex.min_sl_usd) or risk > ex.max_sl_atr_m5 * atr:
        return None, "sl_size"

    sign = 1.0 if setup.is_buy else -1.0
    # Zona lawan yang mengapit entry = harga langsung masuk resistance/support saat order terpicu
    if any(z != setup.zone and z.low <= entry <= z.high for z in zones):
        return None, "obstacle"
    # Kandidat target: zona searah yang seluruhnya di luar entry, bukan zona yang disentuh (risiko #8).
    # BUY membidik tepi bawah resistance, SELL membidik tepi atas support (tepi yang tersentuh duluan).
    if setup.is_buy:
        targets = sorted((z.low, z.label) for z in zones if z != setup.zone and z.low > entry)
    else:
        targets = sorted(((z.high, z.label) for z in zones if z != setup.zone and z.high < entry), reverse=True)

    def rr(price: float) -> float:
        return sign * (price - entry) / risk

    if targets and rr(targets[0][0]) >= ex.min_rr_tp1:
        tp1, tp1_label = targets[0]
        rest = targets[1:]
    elif targets and rr(targets[0][0]) < ex.obstacle_rr:
        return None, "obstacle"
    else:
        tp1, tp1_label = entry + sign * ex.fallback_rr_tp1 * risk, f"{ex.fallback_rr_tp1:g}R"
        rest = [t for t in targets if rr(t[0]) > ex.fallback_rr_tp1]

    tp2_choices = [t for t in rest if sign * (t[0] - tp1) > 0]
    if tp2_choices:
        tp2, tp2_label = tp2_choices[0]
    else:
        tp2_rr = max(ex.fallback_rr_tp2, rr(tp1) + 1.0)
        tp2, tp2_label = entry + sign * tp2_rr * risk, f"{tp2_rr:g}R"

    valid_until = setup.conf_close + pd.Timedelta(minutes=5 * ex.validity_bars)
    return Plan(entry, sl, tp1, tp2, tp1_label, tp2_label, valid_until), "ok"
