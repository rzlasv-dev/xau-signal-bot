"""Format pesan Telegram (HTML)."""

from __future__ import annotations

from datetime import datetime
from html import escape

import pandas as pd

from xaubot.clock import fmt_wib
from xaubot.strategy import Signal

REASONS = {
    "no_trend": "Tidak ada trend H1",
    "no_pullback": "Belum koreksi ke EMA 20",
    "no_confirmation": "Candle konfirmasi lemah",
    "sl_size": "SL terlalu kecil/besar",
    "max_open": "Masih ada sinyal aktif",
    "triggered": "Sudah terpicu sebelum dikirim",
    "invalidated": "SL kena sebelum dikirim",
    "expired": "Kedaluwarsa sebelum dikirim",
    "ok": "Terkirim/valid",
}

EVENTS = {
    "FILLED": "✅ <b>ORDER TERPICU</b>",
    "TP1": "💰 <b>TP1 KENA</b> · tutup 50%, SL geser ke entry",
    "TP2": "🏆 <b>TP2 KENA</b> · target tuntas",
    "BE": "🛡️ <b>SISA POSISI KELUAR DI ENTRY</b> (setelah TP1)",
    "SL": "🛑 <b>STOP LOSS KENA</b>",
    "EXPIRED": "⌛ <b>ORDER KEDALUWARSA</b> · tidak terpicu",
    "CANCELLED": "❌ <b>BATAL</b> · SL tersentuh sebelum entry",
}


def _pips(diff: float, pip: float) -> int:
    return int(round(abs(diff) / pip))


def signal_message(sig: Signal, digits: int = 2, pip: float = 0.1) -> str:
    emoji = "🟢" if sig.is_buy else "🔴"
    kind = "BUY STOP" if sig.is_buy else "SELL STOP"
    f = f"{{:.{digits}f}}"
    rr1 = abs(sig.tp1 - sig.entry) / sig.risk
    rr2 = abs(sig.tp2 - sig.entry) / sig.risk
    body = (
        f"Entry : {f.format(sig.entry)}   SL : {f.format(sig.sl)} (-{_pips(sig.entry - sig.sl, pip)} pips)\n"
        f"TP1   : {f.format(sig.tp1)} (1:{rr1:.1f}R) → tutup 50%, SL ke entry\n"
        f"TP2   : {f.format(sig.tp2)} (1:{rr2:.1f}R)"
    )
    return (
        f"{emoji} <b>{kind} XAU/USD</b>\n"
        f"<pre>{escape(body)}</pre>\n"
        f"🧭 H1    : {escape(sig.trend_note)}\n"
        f"📐 Setup : Pullback ke EMA 20 M5 + candle konfirmasi\n"
        f"⏳ Order berlaku sampai {fmt_wib(pd.Timestamp(sig.valid_until).to_pydatetime())}\n"
        f"<i>Bukan saran keuangan. Kelola risiko sendiri.</i>"
    )


def event_message(sig: Signal, event: str, digits: int = 2) -> str:
    f = f"{{:.{digits}f}}"
    side = "BUY" if sig.is_buy else "SELL"
    lines = [EVENTS.get(event, escape(event)), f"{side} XAU/USD · entry {f.format(sig.entry)}"]
    if event == "FILLED" and sig.fill is not None:
        lines.append(f"Harga fill {f.format(sig.fill)} · SL {f.format(sig.sl)}")
    if sig.result_r is not None and event in ("TP2", "BE", "SL"):
        lines.append(f"Hasil: {sig.result_r:+.2f}R")
    return "\n".join(lines)


def recap_message(stats: dict, now: datetime) -> str:
    wr = "-" if stats["winrate"] is None else f"{stats['winrate']:.0f}%"
    rows = [
        f"Sinyal     : {stats['total']} (terisi {stats['filled']})",
        f"Menang     : TP2 {stats['tp2']} · TP1+BE {stats['be']} · TP1 berjalan {stats['tp1_running']}",
        f"Kalah      : SL {stats['sl']}",
        f"Berjalan   : {stats['running']}",
        f"Tidak terisi: {stats['unfilled']}",
        f"Winrate    : {wr} · Net {stats['net_r']:+.2f}R",
    ]
    if stats["funnel"]:
        rows += ["", "Candle yang dicek:"] + [f"  {REASONS.get(k, k)}: {v}" for k, v in stats["funnel"].items()]
    return (
        f"📊 <b>REKAP HARIAN XAU/USD</b>\n"
        f"Hari trading {escape(stats['day'])} · {fmt_wib(now)}\n"
        f"<pre>{escape(chr(10).join(rows))}</pre>\n"
        f"<i>Hasil sudah termasuk spread &amp; slippage.</i>"
    )
