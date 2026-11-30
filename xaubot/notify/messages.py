"""Template pesan Telegram (HTML; semua teks dinamis di-escape)."""

from __future__ import annotations

import html
from datetime import datetime

from xaubot.core.clock import fmt_wib
from xaubot.execution.trade_sim import CLOSED_BE, ENTRY_FILLED, SL_HIT, TP1_HIT, TP2_HIT
from xaubot.strategy.models import SETUP_TEXT, Signal

PATTERN_TEXT = {"PIN": "Pin bar", "ENGULF": "Engulfing"}
TREND_TEXT = {"UP": "Uptrend (HH/HL)", "DOWN": "Downtrend (LH/LL)", "SIDEWAYS": "Sideways"}


def e(text: object) -> str:
    return html.escape(str(text), quote=False)


def signal_message(sig: Signal, now: datetime, digits: int = 2, pip: float = 0.1) -> str:
    p, st = sig.plan, sig.setup
    buy = st.is_buy
    side = "BUY STOP" if buy else "SELL STOP"
    dot = "🟢" if buy else "🔴"
    fmt = f"{{:.{digits}f}}"
    sl_pips = round(p.risk / pip)
    valid_wib = fmt_wib(p.valid_until.to_pydatetime())
    return (
        f"{dot} <b>{side} XAU/USD</b>\n"
        f"🕒 {e(fmt_wib(now))}\n"
        f"─────────────────\n"
        f"<pre>"
        f"Entry : {fmt.format(p.entry)}\n"
        f"SL    : {fmt.format(p.sl)}  (-{sl_pips} pips)\n"
        f"TP1   : {fmt.format(p.tp1)}  (1:{p.rr1:.1f}R · {e(p.tp1_label)})\n"
        f"TP2   : {fmt.format(p.tp2)}  (1:{p.rr2:.1f}R · {e(p.tp2_label)})"
        f"</pre>\n"
        f"📐 Setup  : {e(SETUP_TEXT[st.kind])} · {e(PATTERN_TEXT[st.formation.kind])}\n"
        f"📍 Level  : {e(st.zone.label)} {fmt.format(st.zone.low)}–{fmt.format(st.zone.high)}\n"
        f"🧭 H1     : {e(TREND_TEXT.get(st.trend.direction, st.trend.direction))}\n"
        f"⏳ Order berlaku sampai {e(valid_wib)}\n"
        f"💡 <i>TP1: tutup 50% lalu geser SL ke entry.</i>"
    )


def lifecycle_message(ev: dict, now: datetime, digits: int = 2) -> str:
    fmt = f"{{:.{digits}f}}"
    icon = {ENTRY_FILLED: "📥", TP1_HIT: "✅", TP2_HIT: "🏆", SL_HIT: "❌", CLOSED_BE: "➖"}.get(ev["event"], "ℹ️")
    side = "BUY" if ev["side"] == "BUY" else "SELL"
    price = f"fill {fmt.format(ev['fill'])}" if ev.get("fill") is not None else f"entry {fmt.format(ev['entry'])}"
    pnl = f"\nHasil: <b>{ev['pnl_r']:+.2f}R</b>" if ev["event"] in (TP1_HIT, TP2_HIT, SL_HIT, CLOSED_BE) else ""
    return (
        f"{icon} <b>{e(ev['text'])}</b>\n"
        f"{side} XAU/USD · {price} · SL {fmt.format(ev['sl'])} · TP1 {fmt.format(ev['tp1'])} · "
        f"TP2 {fmt.format(ev['tp2'])}{pnl}\n"
        f"<code>{e(ev['id'])}</code> · {e(fmt_wib(now))}"
    )


FUNNEL_TEXT = {
    "ok": "Terkirim/valid",
    "no_level": "Pola tanpa level S/R",
    "against_trend": "Melawan trend H1",
    "sl_size": "Ukuran SL di luar batas",
    "obstacle": "Terhalang level < 1R",
    "triggered": "Sudah terpicu sebelum dikirim",
    "invalidated": "SL tersentuh sebelum dikirim",
    "expired": "Kedaluwarsa sebelum dikirim",
    "ambiguous": "Candle ambigu (BUY & SELL)",
    "max_open": "Batas 2 sinyal aktif",
    "level_busy": "Level sedang dipakai",
}


def recap_message(st: dict, now: datetime) -> str:
    lines = [
        f"Sinyal    : {st['total']} (terisi {st['filled']})",
        f"Menang    : TP2 {st['tp2']} · TP1+BE {st['be']} · TP1 berjalan {st['tp1']}",
        f"Kalah     : SL {st['sl']}",
        f"Tidak terisi: {st['unfilled']}",
        f"Winrate   : {st['winrate']:.1f}% · Net {st['net_r']:+.2f}R",
    ]
    if st["by_setup"]:
        lines.append("Setup     : " + ", ".join(f"{k} {v}" for k, v in st["by_setup"].items()))
    if st["funnel"]:
        lines.append("")
        lines.append("Pola yang dievaluasi:")
        lines += [f"  {FUNNEL_TEXT.get(k, k)}: {v}" for k, v in st["funnel"].items()]
    footer = "Hasil sudah termasuk spread & slippage." if st["total"] else "Tidak ada setup valid hari ini."
    return (
        f"📊 <b>REKAP HARIAN XAU/USD</b>\n"
        f"📅 Hari trading <code>{e(st['day'])}</code> · {e(fmt_wib(now))}\n"
        f"─────────────────\n<pre>{e(chr(10).join(lines))}</pre>\n📝 <i>{e(footer)}</i>"
    )
