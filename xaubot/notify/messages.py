"""Template pesan Telegram (HTML, semua teks dinamis di-escape)."""

from __future__ import annotations

import html
from datetime import datetime

from xaubot.execution.trade_sim import SL_HIT, TP1_HIT, TP2_HIT
from xaubot.market.clock import Killzone, fmt_wib
from xaubot.market.context import MarketContext
from xaubot.strategy.m5 import Refinement
from xaubot.strategy.models import Setup

GRADE_ICON = {"A+": "🟣", "A": "🔵", "B": "🟡"}
MODE_TEXT = {
    "LIMIT": "Pasang limit order",
    "RETEST": "Zona sudah disentuh 1x — pasang limit untuk retest",
    "IN_ZONE": "⚡ Harga sedang di zona — entry market / limit di harga ini",
}


def e(text: object) -> str:
    return html.escape(str(text), quote=False)


def _px(value: float, digits: int) -> str:
    return f"{value:.{digits}f}"


def signal_message(setup: Setup, kz: Killzone, now: datetime, digits: int = 2, pip: float = 0.1) -> str:
    p, c = setup.plan, setup.candidate
    side = "BUY" if c.is_buy else "SELL"
    dot = "🟢" if c.is_buy else "🔴"
    sl_pips = round(p.risk / pip)
    icon = GRADE_ICON.get(setup.grade, "⚪")
    event = f"Sweep {', '.join(c.swept)}" if c.event == "SWEEP" else "BOS continuation"
    reasons = "\n".join(f"{'＋' if pts >= 0 else '－'} {e(label)} ({pts:+d})" for label, pts in setup.breakdown)
    warn = "\n⚠️ <b>Melawan struktur 4H — risiko lebih tinggi</b>" if setup.counter_4h else ""
    return (
        f"{dot} <b>{side} LIMIT XAU/USD</b> · {icon} Grade <b>{setup.grade}</b> ({setup.score}/100)\n"
        f"🕒 {e(fmt_wib(now))} · {e(kz.label)}\n"
        f"─────────────────\n"
        f"<pre>"
        f"Entry : {_px(p.entry, digits)}\n"
        f"SL    : {_px(p.sl, digits)}  (-{sl_pips} pips)\n"
        f"TP1   : {_px(p.tp1, digits)}  (1:{p.rr1:.1f}R · {e(p.tp1_label)})\n"
        f"TP2   : {_px(p.tp2, digits)}  (1:{p.rr2:.1f}R · {e(p.tp2_label)})\n"
        f"Zona  : {_px(p.zone_low, digits)} – {_px(p.zone_high, digits)}"
        f"</pre>\n"
        f"📌 {e(MODE_TEXT.get(p.entry_mode, p.entry_mode))}\n"
        f"🧭 {e(event)} → displacement FVG → {e(c.shift)}\n"
        f"📊 <b>Konfluensi</b>\n{reasons}{warn}\n"
        f"💡 <i>TP1: tutup 50% & geser SL ke entry. Limit batal otomatis bila tidak terisi.</i>"
    )


def lifecycle_message(ev: dict, now: datetime, digits: int = 2) -> str:
    side = "BUY" if ev["direction"] == "BULLISH" else "SELL"
    icon = {"ENTRY_FILLED": "📥", TP1_HIT: "✅", TP2_HIT: "🏆", SL_HIT: "❌"}.get(ev["event"], "ℹ️")
    pnl = ""
    if ev["event"] in (TP1_HIT, TP2_HIT, SL_HIT, "CLOSED_BE"):
        pnl = f"\nHasil: <b>{ev['pnl_r']:+.2f}R</b>"
    return (
        f"{icon} <b>{e(ev['text'])}</b>\n"
        f"{side} XAU/USD @ {_px(ev['entry'], digits)} · SL {_px(ev['sl'], digits)} · "
        f"TP1 {_px(ev['tp1'], digits)} · TP2 {_px(ev['tp2'], digits)}{pnl}\n"
        f"<code>{e(ev['id'])}</code> · {e(fmt_wib(now))}"
    )


def refine_message(ref: Refinement, direction: str, now: datetime, digits: int = 2) -> str:
    side = "BUY" if direction == "BULLISH" else "SELL"
    return (
        f"🎯 <b>REFINE M5 · {side} XAU/USD</b>\n"
        f"M5 membentuk CISD + FVG di zona sinyal.\n"
        f"<pre>Entry : {_px(ref.entry, digits)}\nSL    : {_px(ref.sl, digits)}\n"
        f"TP1   : {_px(ref.tp1, digits)} (1:{ref.rr1:.1f}R)</pre>\n"
        f"<i>Opsional: SL lebih tipis, peluang terisi lebih kecil.</i>\n"
        f"<code>{e(ref.signal_id)}</code> · {e(fmt_wib(now))}"
    )


def dashboard_message(
    ctx: MarketContext | None,
    kz: Killzone,
    now: datetime,
    state: dict,
    note: str,
    title: str = "📋 <b>DASHBOARD XAU/USD</b>",
    digits: int = 2,
) -> str:
    lines = [title, f"🕒 {e(fmt_wib(now))} · {e(kz.label)}", "─────────────────"]
    if ctx is not None:
        lines.append(f"Harga  : <b>{_px(ctx.last_close, digits)}</b> · ATR15 {ctx.atr15:.2f}")
        lines.append(f"Bias   : 4H {e(ctx.bias_4h)} · 1H {e(ctx.bias_1h)}")
        if ctx.dr_1h:
            pos = ctx.dr_1h.position(ctx.last_close)
            zone = "Discount" if pos < 0.5 else "Premium"
            lines.append(f"Range1H: {_px(ctx.dr_1h.low, digits)} – {_px(ctx.dr_1h.high, digits)} ({zone} {pos:.0%})")
        above = sorted((p for p in ctx.pools if p.side == "BSL" and p.price > ctx.last_close), key=lambda p: p.price)[
            :3
        ]
        below = sorted((p for p in ctx.pools if p.side == "SSL" and p.price < ctx.last_close), key=lambda p: -p.price)[
            :3
        ]
        if above:
            lines.append("BSL ↑  : " + " · ".join(f"{e(p.name)} {_px(p.price, digits)}" for p in above))
        if below:
            lines.append("SSL ↓  : " + " · ".join(f"{e(p.name)} {_px(p.price, digits)}" for p in below))
    open_sigs = [r for r in state["signals"].values() if r["status"] in ("PENDING", "FILLED", "TP1_HIT")]
    if open_sigs:
        lines.append("")
        lines.append("<b>Sinyal aktif</b>")
        for r in open_sigs:
            side = "BUY" if r["direction"] == "BULLISH" else "SELL"
            lines.append(f"• {side} {_px(r['entry'], digits)} · {e(r['status'])} · Grade {e(r['grade'])}")
    lines.append(f"\n📝 <i>{e(note)}</i>")
    return "\n".join(lines)


FUNNEL_TEXT = {
    "no_displacement": "Tanpa displacement",
    "fvg_too_small": "FVG terlalu kecil",
    "no_shift": "Tanpa CISD/MSS",
    "stale": "Kedaluwarsa (lama)",
    "invalidated": "Invalid",
    "missed": "Terlewat",
    "sl_size": "Ukuran SL",
    "front_run": "TP1 sudah tersentuh",
    "low_score": "Skor kurang",
    "ok": "Lolos",
}


def recap_message(stats: dict, now: datetime) -> str:
    lines = [
        f"Sinyal   : {stats['total']} (Grade: {', '.join(f'{k} {v}' for k, v in stats['by_grade'].items()) or '-'})",
        f"Menang   : TP2 {stats['tp2']} · TP1 {stats['tp1']} · BE {stats['be']}",
        f"Kalah    : SL {stats['sl']}",
        f"Berjalan : {stats['running']} · Pending {stats['pending']} · Tidak terisi {stats['unfilled']}",
        f"Winrate  : {stats['winrate']:.1f}% · Net {stats['net_r']:+.2f}R",
    ]
    funnel = stats.get("funnel") or {}
    if funnel:
        lines.append("")
        lines.append("Funnel kandidat:")
        lines += [f"  {FUNNEL_TEXT.get(k, k)}: {v}" for k, v in funnel.items()]
    footer = (
        "PnL sudah termasuk spread & slippage." if stats["total"] else "Tidak ada setup yang memenuhi syarat hari ini."
    )
    return (
        f"📊 <b>REKAP HARIAN XAU/USD</b>\n"
        f"📅 Hari trading <code>{e(stats['day'])}</code> · {e(fmt_wib(now))}\n"
        f"─────────────────\n<pre>{e(chr(10).join(lines))}</pre>\n📝 <i>{e(footer)}</i>"
    )
