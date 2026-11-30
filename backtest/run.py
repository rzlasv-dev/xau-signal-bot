"""
Backtest walk-forward: menjalankan `Engine` yang SAMA dengan bot live, siklus demi siklus dengan interval
yang sama, memakai data historis yang dipotong sampai waktu simulasi (tanpa melihat masa depan).

  python -m backtest.run --self-test                       # data sintetis (uji mekanik saja)
  python -m backtest.run --csv-m5 xauusd_m5.csv            # data MT5 asli (M15/H1 diresample dari M5)
  python -m backtest.run --csv-m5 m5.csv --tz-offset 2     # bila waktu CSV = UTC+2
"""

from __future__ import annotations

import argparse
import os
import tempfile
from collections import Counter
from datetime import UTC, datetime, timedelta

import pandas as pd

from xaubot.config import Settings, load_settings, override
from xaubot.core.candles import add_atr, normalize_ohlc, resample
from xaubot.execution.trade_sim import SL_HIT, WIN_STATUSES
from xaubot.runner.engine import Engine

SLOT_OFFSET_SECONDS = 20  # sama dengan aligned_sleep_seconds di runner live


class HistoricalData:
    """Penyedia data: hanya candle yang sudah TUTUP pada waktu simulasi `now`."""

    def __init__(self, m5: pd.DataFrame, atr_period: int):
        self.frames = {
            "5min": (m5, 5),
            "15min": (resample(m5, 15, atr_period), 15),
            "1h": (resample(m5, 60, atr_period), 60),
        }
        self.now: datetime | None = None

    def fetch(self, symbol, interval, outputsize, cache_ttl=0, min_bars=20):
        df, tf = self.frames[interval]
        cutoff = pd.Timestamp(self.now) - pd.Timedelta(minutes=tf)
        out = df[df["datetime"] <= cutoff].tail(outputsize).reset_index(drop=True)
        return out if len(out) >= min_bars else None


class SilentSender:
    def __init__(self):
        self.messages: list[str] = []

    def send(self, text: str) -> bool:
        self.messages.append(text)
        return True


def load_ohlc(path: str, tz_offset_hours: float = 0.0) -> pd.DataFrame:
    df = pd.read_csv(path)
    df.columns = [str(c).strip().lower().strip("<>") for c in df.columns]
    if "date" in df.columns and "time" in df.columns and "datetime" not in df.columns:
        df["datetime"] = df["date"].astype(str) + " " + df["time"].astype(str)
    tcol = next((c for c in ("datetime", "timestamp", "time", "date") if c in df.columns), None)
    if tcol is None:
        raise ValueError(f"Kolom waktu tidak ditemukan: {list(df.columns)}")
    df = df.rename(columns={tcol: "datetime"})
    df["datetime"] = pd.to_datetime(df["datetime"], utc=True) - pd.Timedelta(hours=tz_offset_hours)
    return normalize_ohlc(df)


def run_backtest(m5: pd.DataFrame, s: Settings, warmup_days: int = 12) -> dict:
    m5 = add_atr(normalize_ohlc(m5), s.data.atr_period)
    data = HistoricalData(m5, s.data.atr_period)
    sender = SilentSender()
    with tempfile.TemporaryDirectory() as tmp:
        engine = Engine(s, data, sender, os.path.join(tmp, "state.json"))
        engine.keep_history = True
        t = (m5["datetime"].iloc[0] + pd.Timedelta(days=warmup_days)).to_pydatetime()
        end = (m5["datetime"].iloc[-1] + pd.Timedelta(minutes=5)).to_pydatetime()
        while t <= end:
            data.now = t
            interval = engine.cycle(t)
            ts = t.timestamp()
            t = datetime.fromtimestamp((int(ts) // interval + 1) * interval + SLOT_OFFSET_SECONDS, tz=UTC)
        state = engine.state
    return summarize(state, sender.messages)


def summarize(state: dict, messages: list[str]) -> dict:
    sigs = sorted(state["signals"].values(), key=lambda r: r["sent_at"])
    closed = [r for r in sigs if r["status"] in (*WIN_STATUSES, SL_HIT)]
    wins = [r for r in closed if r["status"] in WIN_STATUSES]
    gross_w = sum(r["pnl_r"] for r in closed if r["pnl_r"] > 0)
    gross_l = -sum(r["pnl_r"] for r in closed if r["pnl_r"] < 0)
    equity = peak = max_dd = 0.0
    for r in closed:
        equity += r["pnl_r"]
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    days = {r["trading_day"] for r in sigs}
    funnel = Counter()
    for day in state["funnel"].values():
        funnel.update(day.values())

    def group(key: str) -> dict:
        out: dict[str, dict] = {}
        for r in closed:
            g = out.setdefault(r[key], {"trades": 0, "wins": 0, "net_r": 0.0})
            g["trades"] += 1
            g["wins"] += r["status"] in WIN_STATUSES
            g["net_r"] = round(g["net_r"] + r["pnl_r"], 2)
        return out

    return {
        "signals": len(sigs),
        "active_days": len(days),
        "closed": len(closed),
        "wins": len(wins),
        "winrate": round(100 * len(wins) / len(closed), 1) if closed else 0.0,
        "net_r": round(sum(r["pnl_r"] for r in closed), 2),
        "expectancy": round(sum(r["pnl_r"] for r in closed) / len(closed), 3) if closed else 0.0,
        "profit_factor": round(gross_w / gross_l, 2) if gross_l else (float("inf") if gross_w else 0.0),
        "max_dd_r": round(max_dd, 2),
        "statuses": dict(Counter(r["status"] for r in sigs)),
        "by_setup": group("setup"),
        "by_side": group("side"),
        "funnel": dict(funnel.most_common()),
        "messages": len(messages),
        "trades": sigs,
    }


def print_summary(res: dict, trading_days: int) -> None:
    per_day = res["signals"] / trading_days if trading_days else 0
    print(f"Sinyal: {res['signals']} dalam {trading_days} hari trading ({per_day:.1f}/hari) | Selesai: {res['closed']}")
    print(
        f"Winrate: {res['winrate']}% | Net: {res['net_r']:+}R | Expectancy: {res['expectancy']:+}R | "
        f"PF: {res['profit_factor']} | MaxDD: {res['max_dd_r']}R"
    )
    print(f"Status: {res['statuses']}")
    print(f"Per setup: {res['by_setup']}")
    print(f"Per arah: {res['by_side']}")
    print(f"Funnel pola: {res['funnel']}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Backtest XAU/USD price action bot")
    ap.add_argument("--csv-m5", help="CSV M5 (MT5: Date,Time,Open,High,Low,Close atau datetime,open,...)")
    ap.add_argument("--tz-offset", type=float, default=0.0, help="Offset jam waktu CSV terhadap UTC")
    ap.add_argument("--spread", type=float)
    ap.add_argument("--self-test", action="store_true", help="Data sintetis (uji mekanik, bukan data pasar)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--days", type=int, default=40)
    args = ap.parse_args()

    s = load_settings()
    if args.spread is not None:
        s = override(s, "costs", spread=args.spread)
    if args.self_test:
        from backtest.synthetic import generate_m5

        m5 = generate_m5(args.seed, args.days)
        print("⚠️  Data sintetis (random walk): winrate/R tidak bermakna, hanya uji mekanik.")
    else:
        if not args.csv_m5:
            ap.error("--csv-m5 wajib (atau --self-test)")
        m5 = load_ohlc(args.csv_m5, args.tz_offset)
    res = run_backtest(m5, s)
    start = m5["datetime"].iloc[0] + timedelta(days=12)
    trading_days = m5[m5["datetime"] >= start]["datetime"].dt.date.nunique()
    print_summary(res, trading_days)


if __name__ == "__main__":
    main()
