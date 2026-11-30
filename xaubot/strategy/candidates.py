"""
Tahap WAJIB 1–3 pada candle 15M closed:
  1. Event likuiditas: sweep pool yang sudah terbentuk (first-take) ATAU BOS continuation.
  2. Displacement + FVG yang lahir dekat titik event.
  3. Structure shift: close menembus CISD / MSS dalam `shift_window` bar.
Setiap titik event yang gagal dicatat alasan penolakannya (funnel) satu kali.
"""

from __future__ import annotations

import pandas as pd

from xaubot.config import Settings
from xaubot.market.context import MarketContext
from xaubot.market.structure import BEARISH, BULLISH, is_fractal_high, is_fractal_low
from xaubot.strategy.models import BUY, SELL, Candidate


def is_displacement(
    body: float,
    rng: float,
    atr: float,
    body_atr: float,
    body_ratio: float,
    alt_range_atr: float,
    alt_body_ratio: float,
    max_range_atr: float,
) -> bool:
    """Body kuat ATAU candle lebar dengan body dominan; candle news spike ekstrem ditolak."""
    if rng <= 0 or atr <= 0 or rng > max_range_atr * atr:
        return False
    ratio = body / rng
    strong_body = body >= body_atr * atr and ratio >= body_ratio
    wide_range = rng >= alt_range_atr * atr and ratio >= alt_body_ratio
    return strong_body or wide_range


def cisd_level(df: pd.DataFrame, origin_idx: int, direction: str, lookback: int = 6) -> float:
    """
    CISD: open candle pertama dari rangkaian delivery menuju titik sweep.
    BUY -> rangkaian candle turun sebelum low; SELL -> rangkaian candle naik sebelum high.
    """
    opens: list[float] = []
    for i in range(origin_idx, max(-1, origin_idx - lookback - 1), -1):
        row = df.iloc[i]
        against = row["close"] < row["open"] if direction == BUY else row["close"] > row["open"]
        if against:
            opens.append(float(row["open"]))
        elif opens:
            break
    if not opens:
        row = df.iloc[origin_idx]
        return float(row["high"] if direction == BUY else row["low"])
    return max(opens) if direction == BUY else min(opens)


def mss_level(df: pd.DataFrame, origin_idx: int, direction: str, lookback: int = 20) -> float | None:
    """MSS: swing berlawanan terakhir (fractal 2-1, fallback 1-1) sebelum titik sweep."""
    start = max(0, origin_idx - lookback)
    highs = df["high"].to_numpy(dtype=float)
    lows = df["low"].to_numpy(dtype=float)
    for left, right in ((2, 1), (1, 1)):
        for i in range(origin_idx - right, start + left - 1, -1):
            if direction == BUY and is_fractal_high(highs, i, left, right):
                return float(highs[i])
            if direction == SELL and is_fractal_low(lows, i, left, right):
                return float(lows[i])
    return None


def _sweeps(df: pd.DataFrame, ctx: MarketContext, origin: int, direction: str, s: Settings) -> list[str]:
    """Nama pool yang disapu oleh bar `origin` (pool terbentuk sebelumnya & belum pernah diambil)."""
    row = df.iloc[origin]
    origin_ts = pd.Timestamp(row["datetime"])
    is_buy = direction == BUY
    ext = float(row["low"] if is_buy else row["high"])
    reclaim = df.iloc[origin : min(len(df), origin + s.strategy.reclaim_bars)]
    first_take_cutoff = pd.Timestamp(df["datetime"].iloc[max(0, origin - s.strategy.origin_window)])
    names: list[str] = []
    for pool in ctx.pools_on("SSL" if is_buy else "BSL"):
        if pool.formed_at > origin_ts:
            continue
        beyond = ext < pool.price if is_buy else ext > pool.price
        if not beyond:
            continue
        # Pool harus masih "utuh" sebelum gerakan sweep ini dimulai (likuiditas hanya diambil sekali)
        before = df[(df["datetime"] >= pool.formed_at) & (df["datetime"] < first_take_cutoff)]
        taken_before = (before["low"] < pool.price).any() if is_buy else (before["high"] > pool.price).any()
        if taken_before:
            continue
        closes = reclaim["close"]
        outside = (closes < pool.price).sum() if is_buy else (closes > pool.price).sum()
        back_in = (closes > pool.price).any() if is_buy else (closes < pool.price).any()
        if outside <= 1 and back_in:
            names.append(pool.name)
    return list(dict.fromkeys(names))


def _bos_origin(df: pd.DataFrame, ctx: MarketContext, direction: str, scan_start: int) -> dict[int, str]:
    """Titik origin impuls BOS continuation (searah bias 4H atau 1H) di jendela scan."""
    if direction not in (ctx.bias_4h, ctx.bias_1h):
        return {}
    out: dict[int, str] = {}
    for ev in ctx.structure_15m.events:
        if ev.direction != direction or ev.idx < scan_start:
            continue
        seg = df.iloc[ev.swing_idx : ev.idx + 1]
        if len(seg) == 0:
            continue
        origin = int(seg["low"].idxmin() if direction == BUY else seg["high"].idxmax())
        out[origin] = "BOS"
    return out


def find_candidates(closed: pd.DataFrame, ctx: MarketContext, s: Settings) -> tuple[list[Candidate], dict[str, str]]:
    st = s.strategy
    n = len(closed)
    last = n - 1
    candidates: list[Candidate] = []
    funnel: dict[str, str] = {}
    if n < 30:
        return candidates, funnel

    scan_start = max(st.origin_window + 1, n - st.scan_bars)
    atrs = closed["atr"].to_numpy(dtype=float)

    for direction in (BUY, SELL):
        is_buy = direction == BUY
        col = "low" if is_buy else "high"
        ext_series = closed[col].to_numpy(dtype=float)
        bos_origins = _bos_origin(closed, ctx, direction, scan_start) if st.allow_bos_continuation else {}

        origins = set(range(scan_start, last - 1))
        origins |= {o for o in bos_origins if st.origin_window < o < last - 1}
        for origin in sorted(origins):
            lo = max(0, origin - st.origin_window)
            hi = min(last, origin + st.origin_window)
            window = ext_series[lo : hi + 1]
            is_extreme = ext_series[origin] <= window.min() if is_buy else ext_series[origin] >= window.max()
            if not is_extreme:
                continue

            swept = _sweeps(closed, ctx, origin, direction, s)
            event = "SWEEP" if swept else bos_origins.get(origin)
            if event is None:
                continue  # bukan event likuiditas: tidak dihitung sebagai kandidat

            origin_row = closed.iloc[origin]
            origin_ts = pd.Timestamp(origin_row["datetime"])
            origin_ext = float(ext_series[origin])
            key = f"{direction[:4]}_{origin_ts:%Y%m%d%H%M}"
            cisd = cisd_level(closed, origin, direction)
            mss = mss_level(closed, origin, direction)

            stage = "no_displacement"
            found = False
            for j in range(max(origin, 1), min(origin + st.max_fvg_from_origin, last - 1) + 1):
                c1, c2, c3 = closed.iloc[j - 1], closed.iloc[j], closed.iloc[j + 1]
                body = abs(float(c2["close"]) - float(c2["open"]))
                rng = float(c2["high"]) - float(c2["low"])
                bull_body = c2["close"] > c2["open"]
                if bull_body != is_buy:
                    continue
                if not is_displacement(
                    body,
                    rng,
                    atrs[j],
                    st.disp_body_atr,
                    st.disp_body_ratio,
                    st.disp_alt_range_atr,
                    st.disp_alt_body_ratio,
                    st.disp_max_range_atr,
                ):
                    continue
                if is_buy:
                    fvg_bot, fvg_top = float(c1["high"]), float(c3["low"])
                else:
                    fvg_bot, fvg_top = float(c3["high"]), float(c1["low"])
                if fvg_top - fvg_bot < st.min_fvg_atr * atrs[j]:
                    if stage == "no_displacement":
                        stage = "fvg_too_small"
                    continue

                if event == "BOS":
                    shift = "BOS"
                else:
                    win = closed.iloc[j : min(n, j + st.shift_window)]["close"]
                    shift = None
                    if is_buy:
                        if (win > cisd).any():
                            shift = "CISD"
                        elif mss is not None and (win > mss).any():
                            shift = "MSS"
                    else:
                        if (win < cisd).any():
                            shift = "CISD"
                        elif mss is not None and (win < mss).any():
                            shift = "MSS"
                if shift is None:
                    stage = "no_shift"
                    continue

                found = True
                candidates.append(
                    Candidate(
                        direction=direction,
                        event=event,
                        origin_idx=origin,
                        origin_ts=origin_ts,
                        origin_ext=origin_ext,
                        swept=tuple(swept),
                        c2_idx=j,
                        c2_ts=pd.Timestamp(c2["datetime"]),
                        c3_idx=j + 1,
                        c3_ts=pd.Timestamp(c3["datetime"]),
                        fvg_bot=fvg_bot,
                        fvg_top=fvg_top,
                        disp_range_atr=float(rng / atrs[j]),
                        shift=shift,
                    )
                )
            if not found:
                funnel[key] = stage
    return candidates, funnel


__all__ = ["find_candidates", "is_displacement", "cisd_level", "mss_level", "BULLISH", "BEARISH"]
