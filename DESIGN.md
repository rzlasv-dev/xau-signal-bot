# DESIGN.md — Bot Sinyal XAU/USD Generasi 2

## 1. Tujuan
Mengirim sinyal entry XAU/USD yang **langsung bisa dieksekusi** (limit order lengkap entry/SL/TP),
dengan frekuensi yang bisa diatur (`min_grade`), dan setiap sinyal menjelaskan alasannya (skor konfluensi).

## 2. Arsitektur

```
xaubot/
  config/settings.toml      semua parameter (strategi, sesi, biaya broker, TTL, grade minimal)
  config/__init__.py        loader TOML -> dataclass Settings (frozen, validasi kunci & nilai)
  data/twelvedata.py        klien Twelve Data (retry, cache TTL, jeda request, sensor rahasia)
  data/indicators.py        ATR Wilder, split candle closed/live, resample 1H & blok hari trading
  market/clock.py           NY/WIB, hari trading (17:00 NY), killzone, jam pasar, rollover
  market/structure.py       swing kausal, BOS by close, dealing range, FVG HTF unmitigated
  market/liquidity.py       pool bertimestamp: PDH/PDL, PWH/PWL, Asia, London, EQH/EQL, swing 15M
  market/context.py         konteks HTF per siklus (bias 4H/1H, range 1H, pool, PD array)
  strategy/candidates.py    tahap WAJIB 1–3 + funnel
  strategy/planner.py       tahap WAJIB 4: entry, SL, TP, validasi
  strategy/scoring.py       skor konfluensi + grade
  strategy/pipeline.py      orkestrasi scan
  strategy/m5.py            refine M5 opsional
  execution/trade_sim.py    state machine Bid/Ask (dipakai live & backtest)
  execution/lifecycle.py    state.json, advance_signal, expiry, jurnal, funnel, rekap
  notify/telegram.py        pengirim aman (potong HTML, retry, fallback plain-text)
  notify/messages.py        template pesan
  runner/engine.py          satu siklus kerja (dipakai semua mode)
  runner/__main__.py        mode relay (GitHub Actions), daemon (Termux/VPS), once
backtest/run.py             walk-forward memakai scan & evaluate_signals yang sama
backtest/synthetic.py       data sintetis untuk self-test (bukan data pasar)
scripts/                    termux-setup.sh, run-daemon.sh
.github/workflows/bot.yml   estafet 5,5 jam via GITHUB_TOKEN + parkir akhir pekan
```

## 3. Logika sinyal

Scan setiap siklus (5 menit) pada candle 15M yang sudah tutup, hanya di killzone London (02:00–05:00 NY)
dan NY (07:00–11:00 NY); Asia opsional (`asia_kz_enabled`).

### 3.1 Tahap WAJIB (hanya 4)
1. **Event likuiditas**: titik ekstrem lokal (±3 bar) yang menyapu pool yang SUDAH terbentuk dan belum
   pernah diambil (PDH/PDL, PWH/PWL, Asia, London, EQH/EQL, 3 swing 15M terakhir); maksimal 1 close di luar
   level dan ada close kembali dalam 3 bar. ATAU **BOS continuation** 15M searah bias 4H/1H.
2. **Displacement + FVG**: candle body ≥0.7 ATR & ≥55% range, ATAU range ≥1.2 ATR & body ≥50%;
   range ≤3.2 ATR (news spike ditolak). FVG ≥0.15 ATR, displacement ≤6 bar dari titik event.
3. **Structure shift**: close menembus CISD atau MSS dalam ≤4 bar sejak displacement (BOS = otomatis).
4. **Rencana valid**: FVG belum ditembus close & ekstrem sweep belum tersentuh lagi; umur ≤12 bar;
   SL di balik ekstrem − 0.3 ATR (+spread untuk SELL), jarak SL 0.4–3.0 ATR; RR TP1 ≥1.5 dihitung dari
   entry realistis; TP1 belum tersentuh; bila harga sudah retest lalu lari >0.8 ATR → terlewat.

### 3.2 Skor konfluensi (0–100)
| Faktor | Poin |
|---|---|
| Searah struktur 4H | +20 (melawan 4H: −15) |
| Searah bias 1H | +10 |
| Entry di discount (BUY) / premium (SELL) range 1H | +10 |
| Sweep pool sesi (bukan sekadar swing 15M) | +15 |
| FVG overlap OTE 0.618–0.786 (atau 0.786–0.886: +10) | +15 |
| Order block overlap FVG | +10 |
| Di dalam PD array HTF searah (FVG 4H/1H) | +10 |
| Silver Bullet (03–04 / 10–11 NY) | +5 |
| Displacement kuat (range ≥1.5 ATR) | +5 |
| Pool lawan menghalangi sebelum TP1 | −10 |

Grade **A+ ≥75, A ≥60, B ≥45**; di bawah B tidak dikirim. `min_grade` (default B) mengatur frekuensi.
Satu titik event = maksimal satu sinyal (FVG dengan skor tertinggi).

### 3.3 Rencana trade
- **Entry**: 0.705 leg bila FVG overlap OTE, selain itu CE (50%) FVG. Leg Fibonacci dikunci sampai
  candle pertama yang kembali ke FVG. Mode: `LIMIT`, `RETEST` (zona sudah disentuh, harga belum lari),
  `IN_ZONE` (harga di zona → entry = harga sekarang).
- **TP1**: Draw on Liquidity terdekat (pool belum tersapu / batas range 1H) yang memenuhi RR minimum;
  fallback Fib −0.272 atau 2R. **TP2**: DOL berikutnya ≥2.5R / Fib −0.618 / 3R. Kelola: 50% di TP1, sisa BE.
- **Masa berlaku limit**: 240 menit sejak dikirim atau rollover 17:00 NY. Dibatalkan bila struktur 4H
  berbalik (kecuali sinyal counter-4H).
- **Refine M5** (`[m5] refine = true`): sesudah harga menyentuh zona, M5 CISD + FVG → pesan entry/SL lebih tipis.

### 3.4 Funnel
Setiap titik event menyimpan satu alasan per hari trading (`no_displacement`, `fvg_too_small`, `no_shift`,
`stale`, `invalidated`, `missed`, `sl_size`, `front_run`, `low_score`, `ok`). "ok" tidak pernah ditimpa;
"stale" tidak menimpa alasan lain. Ringkasan muncul di log `[FUNNEL]` dan rekap harian.

## 4. Teknis
- Data Twelve Data (`15min`, `5min` hanya saat ada sinyal terbuka, `4h` cache 15 menit, `1day` cache 4 jam):
  ±300 request/hari, di bawah kuota gratis 800/hari.
- Telegram: sinyal, update lifecycle, refine M5, dashboard tiap 3 jam (19:00–04:00 WIB), rekap ~05:00 WIB.
- GitHub Actions: estafet 5,5 jam via `GITHUB_TOKEN`; parkir saat akhir pekan; cron cadangan + cron
  pembukaan Minggu. **Repo private** = kuota menit terbatas (lihat README).
- Termux/VPS: `scripts/run-daemon.sh` (mode daemon, restart otomatis).
