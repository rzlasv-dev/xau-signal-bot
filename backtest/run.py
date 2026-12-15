"""
Backtest memakai ENGINE YANG SAMA dengan bot live (data & Telegram diganti versi palsu).

  python -m backtest.run --self-test                 # uji mekanik di data sintetis (bukan bukti profit)
  python -m backtest.run --csv-m5 xauusd_m5.csv      # data MT5 asli; H1 dibuat dari M5
  python -m backtest.run --csv-m5 data.csv --tz-offset 2   # jam server broker UTC+2

CSV: kolom datetime,open,high,low,close — atau ekspor MT5 (<DATE>,<TIME>,<OPEN>,<HIGH>,<LOW>,<CLOSE>,...).
"""

from __future__ import annotations

import argparse
import os
import tempfile
from collections import Counter
from datetime import timedelta

import numpy as np
import pandas as pd

from xaubot import state as st
from xaubot.candles import normalize, resample, with_atr
from xaubot.config import Settings, load_settings
from xaubot.engine import Engine


class ReplayData:
    """Mengembalikan hanya candle yang SUDAH tutup pada waktu simulasi (tanpa mengintip masa depan)."""

    def __init__(self, m5: pd.DataFrame, atr_period: int):
        self.frames = {"5min": (with_atr(m5, atr_period), 5), "1h": (resample(m5, 60, atr_period), 60)}
        self.now = pd.Timestamp("1970-01-01", tz="UTC")

    def fetch(self, symbol, interval, outputsize, cache_ttl=0, min_bars=20):
        df, minutes = self.frames[interval]
        closed = df[(df["datetime"] + pd.Timedelta(minutes=minutes)) <= self.now]
        return closed.tail(outputsize).reset_index(drop=True)


class Silent:
    def __init__(self):
        self.messages: list[str] = []

    def send(self, html_text: str) -> bool:
        self.messages.append(html_text)
        return True


def load_csv(path: str, tz_offset_hours: float = 0.0) -> pd.DataFrame:
    raw = pd.read_csv(path, sep=None, engine="python")
    raw.columns = [str(c).strip("<>").strip().lower() for c in raw.columns]
    if "datetime" not in raw.columns:
        if {"date", "time"} <= set(raw.columns):
            raw["datetime"] = raw["date"].astype(str) + " " + raw["time"].astype(str)
        else:
            raise ValueError("CSV butuh kolom datetime atau date+time")
    raw["datetime"] = pd.to_datetime(raw["datetime"].astype(str).str.replace(".", "-", regex=False))
    raw["datetime"] = raw["datetime"] - pd.Timedelta(hours=tz_offset_hours)
    return normalize(raw)


def synthetic_m5(days: int = 20, seed: int = 7) -> pd.DataFrame:
    """Harga acak bergantian trend naik/turun — hanya untuk menguji mekanik, bukan profit."""
    rng = np.random.default_rng(seed)
    n = days * 288
    drift = np.repeat(rng.choice([0.04, -0.04, 0.0], size=n // 96 + 1), 96)[:n]
    close = 2600 + np.cumsum(drift + rng.normal(0, 0.6, n))
    open_ = np.concatenate([[close[0]], close[:-1]])
    wick = np.abs(rng.normal(0, 0.5, n))
    high = np.maximum(open_, close) + wick
    low = np.minimum(open_, close) - np.abs(rng.normal(0, 0.5, n))
    start = pd.Timestamp("2026-11-02 00:00", tz="UTC")  # Senin
    times = pd.date_range(start, periods=n, freq="5min")
    df = pd.DataFrame({"datetime": times, "open": open_, "high": high, "low": low, "close": close})
    return normalize(df)


def run_backtest(m5: pd.DataFrame, s: Settings) -> dict:
    data, sender = ReplayData(m5, s.data.atr_period), Silent()
    with tempfile.TemporaryDirectory() as tmp:
        engine = Engine(s, data, sender, state_path=os.path.join(tmp, "state.json"), keep_history=True)
        for t in m5["datetime"]:
            data.now = t + pd.Timedelta(minutes=5) + timedelta(seconds=20)
            engine.cycle(data.now.to_pydatetime())
        sigs = st.signals(engine.state)
    status = Counter(s_.status for s_ in sigs)
    filled = [x for x in sigs if x.fill is not None]
    closed = [x for x in filled if x.closed_at]
    wins = sum(1 for x in closed if x.status in ("TP2", "BE"))
    losses = sum(1 for x in closed if x.status == "SL")
    return {
        "signals": len(sigs),
        "filled": len(filled),
        "status": dict(status),
        "winrate": round(100 * wins / (wins + losses), 1) if wins + losses else None,
        "net_r": round(sum(x.result_r or 0 for x in closed), 2),
        "by_side": dict(Counter(x.side for x in sigs)),
        "messages": len(sender.messages),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Backtest XAU/USD trend pullback")
    ap.add_argument("--csv-m5")
    ap.add_argument("--tz-offset", type=float, default=0.0)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    s = load_settings()
    if args.self_test:
        m5 = synthetic_m5()
    elif args.csv_m5:
        m5 = load_csv(args.csv_m5, args.tz_offset)
    else:
        ap.error("pakai --self-test atau --csv-m5 FILE")
    print(f"Data: {len(m5)} candle M5 ({m5['datetime'].iloc[0]} s.d. {m5['datetime'].iloc[-1]})")
    for k, v in run_backtest(m5, s).items():
        print(f"{k:9}: {v}")
    if args.self_test:
        print("Catatan: data sintetis hanya menguji mekanik bot, bukan bukti strategi untung.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
