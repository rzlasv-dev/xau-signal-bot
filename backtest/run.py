"""
Backtester walk-forward zero-lookahead. Memakai `scan` (strategi) dan `evaluate_signals` (lifecycle)
yang SAMA dengan bot live, sehingga hasil backtest mencerminkan perilaku live.

Contoh:
  python -m backtest.run --self-test
  python -m backtest.run --csv-15m xau_m15.csv --csv-5m xau_m5.csv --spread 0.15 --min-grade A
CSV dari MT5: kolom waktu (datetime/time/date) + open/high/low/close, zona waktu UTC
(gunakan --tz-offset bila waktu server broker bukan UTC, contoh Exness = UTC+0).
"""

from __future__ import annotations

import argparse
from collections import Counter

import pandas as pd

from xaubot.config import Settings, load_settings, override
from xaubot.data.indicators import add_atr, normalize_ohlc
from xaubot.execution import lifecycle as lc
from xaubot.execution.trade_sim import SL_HIT, WIN_STATUSES
from xaubot.market.clock import is_market_closed, is_rollover_break, killzone
from xaubot.strategy.pipeline import scan


def load_ohlc(path: str, tz_offset_hours: float = 0.0) -> pd.DataFrame:
    df = pd.read_json(path) if path.lower().endswith(".json") else pd.read_csv(path)
    df.columns = [str(c).strip().lower().strip("<>") for c in df.columns]
    if "date" in df.columns and "time" in df.columns and "datetime" not in df.columns:
        df["datetime"] = df["date"].astype(str) + " " + df["time"].astype(str)
    tcol = next((c for c in ("datetime", "timestamp", "time", "date") if c in df.columns), None)
    if tcol is None:
        raise ValueError(f"Kolom waktu tidak ditemukan di {path}: {list(df.columns)}")
    df = df.rename(columns={tcol: "datetime"})
    df["datetime"] = pd.to_datetime(df["datetime"], utc=True) - pd.Timedelta(hours=tz_offset_hours)
    return normalize_ohlc(df[["datetime", "open", "high", "low", "close"]])


def run_backtest(
    df15: pd.DataFrame,
    df5: pd.DataFrame | None,
    s: Settings,
    warmup: int = 150,
    lookback: int = 500,
) -> dict:
    df15 = add_atr(normalize_ohlc(df15), s.data.atr_period)
    if df5 is not None:
        df5 = add_atr(normalize_ohlc(df5), s.data.atr_period)
    state = lc.default_state()
    bias_4h = None

    for i in range(warmup, len(df15)):
        bar_open = df15["datetime"].iloc[i]
        now = (bar_open + pd.Timedelta(minutes=15)).to_pydatetime()

        # 1) Lifecycle pada bar intrabar (M5 bila ada) di rentang [bar_open, now)
        if lc.has_open_signals(state):
            if df5 is not None:
                bars = df5[(df5["datetime"] >= bar_open) & (df5["datetime"] < pd.Timestamp(now))]
                tf = 5
            else:
                bars = df15.iloc[i : i + 1]
                tf = 15
            lc.evaluate_signals(state, bars, None, tf, now, s, bias_4h=bias_4h, prune_state=False)

        # 2) Scan setup baru (hanya killzone & pasar buka)
        kz = killzone(now, s.sessions)
        if not kz.active or is_market_closed(now) or is_rollover_break(now):
            continue
        window = df15.iloc[max(0, i - lookback + 1) : i + 1]
        result = scan(window, s, now, kz=kz)
        if result.context is not None:
            bias_4h = result.context.bias_4h
        lc.record_funnel(state, now, result.funnel)
        for setup in result.setups:
            if not lc.already_sent(state, setup):
                lc.register_signal(state, setup, now, kz.label, s, kz.name)

    return summarize(state)


def summarize(state: dict) -> dict:
    sigs = sorted(state["signals"].values(), key=lambda r: r["sent_at"])
    filled = [r for r in sigs if r["status"] in (*WIN_STATUSES, SL_HIT, "FILLED")]
    closed = [r for r in sigs if r["status"] in (*WIN_STATUSES, SL_HIT)]
    wins = [r for r in closed if r["status"] in WIN_STATUSES]
    gross_win = sum(r["pnl_r"] for r in closed if r["pnl_r"] > 0)
    gross_loss = -sum(r["pnl_r"] for r in closed if r["pnl_r"] < 0)
    equity, peak, max_dd = 0.0, 0.0, 0.0
    for r in closed:
        equity += r["pnl_r"]
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)

    def _group(key: str) -> dict:
        out: dict[str, dict] = {}
        for r in closed:
            g = out.setdefault(str(r[key]), {"trades": 0, "wins": 0, "net_r": 0.0})
            g["trades"] += 1
            g["wins"] += r["status"] in WIN_STATUSES
            g["net_r"] = round(g["net_r"] + r["pnl_r"], 2)
        return out

    funnel = Counter()
    for day in state["funnel"].values():
        funnel.update(day.values())
    return {
        "signals": len(sigs),
        "filled": len(filled),
        "closed": len(closed),
        "wins": len(wins),
        "losses": len(closed) - len(wins),
        "winrate": round(100 * len(wins) / len(closed), 1) if closed else 0.0,
        "net_r": round(sum(r["pnl_r"] for r in closed), 2),
        "expectancy": round(sum(r["pnl_r"] for r in closed) / len(closed), 3) if closed else 0.0,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else float("inf") if gross_win else 0.0,
        "max_dd_r": round(max_dd, 2),
        "unfilled": dict(Counter(r["status"] for r in sigs if r not in filled)),
        "by_grade": _group("grade"),
        "by_session": _group("session"),
        "funnel": dict(funnel.most_common()),
        "trades": sigs,
    }


def print_summary(res: dict) -> None:
    print(
        f"Sinyal: {res['signals']} | Terisi: {res['filled']} | Selesai: {res['closed']} "
        f"| Menang: {res['wins']} | Kalah: {res['losses']}"
    )
    print(
        f"Winrate: {res['winrate']}% | Net: {res['net_r']:+}R | Expectancy: {res['expectancy']:+}R/trade "
        f"| PF: {res['profit_factor']} | MaxDD: {res['max_dd_r']}R"
    )
    print(f"Tidak terisi: {res['unfilled']}")
    print(f"Per grade: {res['by_grade']}")
    print(f"Per sesi: {res['by_session']}")
    print(f"Funnel kandidat: {res['funnel']}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Backtest XAU/USD signal bot")
    ap.add_argument("--csv-15m")
    ap.add_argument("--csv-5m")
    ap.add_argument("--tz-offset", type=float, default=0.0, help="Offset jam waktu CSV terhadap UTC")
    ap.add_argument("--spread", type=float)
    ap.add_argument("--slippage", type=float)
    ap.add_argument("--min-grade", choices=["A+", "A", "B"])
    ap.add_argument("--self-test", action="store_true", help="Jalankan pada data sintetis (bukan data pasar)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--days", type=int, default=20)
    args = ap.parse_args()

    s = load_settings()
    if args.spread is not None or args.slippage is not None:
        s = override(
            s,
            "costs",
            spread=args.spread if args.spread is not None else s.costs.spread,
            slippage=args.slippage if args.slippage is not None else s.costs.slippage,
        )
    if args.min_grade:
        s = override(s, "grades", min_grade=args.min_grade)

    if args.self_test:
        from backtest.synthetic import generate

        df15, df5 = generate(args.seed, args.days)
        print("⚠️  Data sintetis (random walk): angka winrate/R tidak bermakna, hanya uji mekanik.")
    else:
        if not args.csv_15m:
            ap.error("--csv-15m wajib (atau gunakan --self-test)")
        df15 = load_ohlc(args.csv_15m, args.tz_offset)
        df5 = load_ohlc(args.csv_5m, args.tz_offset) if args.csv_5m else None
    print_summary(run_backtest(df15, df5, s))


if __name__ == "__main__":
    main()
