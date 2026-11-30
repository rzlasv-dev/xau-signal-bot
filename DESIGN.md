# DESIGN.md — XAU/USD Price Action Signal Bot

Spesifikasi hasil wawancara dengan pemilik repo (30 Nov 2026). Semua angka bisa diubah di
`xaubot/config/settings.toml`. Konvensi harga: data Twelve Data = **BID**; ASK = BID + spread.

## 1. Strategi

### 1.1 Trend H1 (candle H1 yang sudah tutup)
- Swing fractal 2-kiri/2-kanan, bergantian high-low, amplitudo ≥ `trend.min_swing_atr` × ATR H1.
- **UP**: 2 swing high terakhir naik **dan** 2 swing low terakhir naik, dan close H1 terakhir belum
  menembus swing low terakhir. **DOWN**: kebalikannya. Selain itu **SIDEWAYS**.
- Leg H1 terakhir (untuk pullback): UP = swing low terakhir → high tertinggi sesudahnya.

### 1.2 Level support/resistance
Sumber (hanya yang sudah terbentuk **sebelum** candle konfirmasi dibuka):
- **Swing H1** (±10 hari) yang disentuh ≥ 2× (swing itu sendiri + ≥1 sentuhan lain, toleransi 0.25 ATR H1).
- **Level harian** dari H1 per hari trading (17:00 NY): PDH, PDL, open hari ini; PWH, PWL (minggu trading lalu).
- **Swing M15** (±2 hari).
Level berdekatan (≤ 0.25 ATR H1) digabung menjadi zona; lebar zona maksimal 0.5 ATR H1.

### 1.3 Pola candle konfirmasi (M5, sudah tutup)
- Range candle ≥ 0.5 ATR M5 (candle mini diabaikan).
- **Pin bar bullish**: ekor bawah ≥ 2× body, ekor bawah ≥ 50% range, ekor atas ≤ 25% range (bearish: cermin).
- **Engulfing bullish**: candle sebelumnya bearish (body > 0.05 ATR), candle sekarang bullish, open ≤ close
  sebelumnya, close ≥ open sebelumnya, body lebih besar. Formasi = 2 candle (ekstremnya untuk sentuhan & SL).

### 1.4 Setup (BUY; SELL = cermin)
Formasi menyentuh zona support: low formasi ≤ batas atas zona + 0.2 ATR M5, tidak menembus lebih dari
1 ATR M5 di bawah zona, dan close candle konfirmasi ≥ batas atas zona.
Prioritas (satu candle = satu sinyal):
1. **Breakout + retest**: dalam 24 candle M5 sebelumnya ada close > batas atas zona + 0.1 ATR, sebelumnya
   harga di bawah zona, dan sejak breakout tidak ada close kembali di bawah zona. Wajib trend H1 = UP.
2. **Pullback**: trend H1 = UP dan low formasi sudah koreksi ≥ 38.2% dari leg H1 terakhir.
3. **Rejection**: trend H1 = UP, atau SIDEWAYS (SIDEWAYS: BUY di support & SELL di resistance).
BUY saat trend H1 = DOWN ditolak.

### 1.5 Rencana trade
- **Entry buy stop** (harga ASK) = high candle konfirmasi + buffer + spread → terpicu saat BID menyentuh high.
  **Sell stop** (BID) = low candle konfirmasi − buffer.
- **SL buy** (BID) = low formasi − 0.1 ATR M5. **SL sell** (dinilai di ASK) = high formasi + 0.1 ATR M5 + spread.
- Jarak SL wajib 0.5–4.0 ATR M5 dan minimal $1.50 (≈6× spread).
- **TP1** = zona S/R berikutnya searah (tepi terdekat), bukan zona yang disentuh, dan RR ≥ 1.5.
  Bila RR level berikutnya < 1.0 → setup dilewati (terhalang). Bila 1.0–1.5 atau tidak ada level → TP1 = 2R.
  **TP2** = zona berikutnya sesudah TP1, fallback 3R.
- **Masa berlaku**: 6 candle M5 setelah candle konfirmasi tutup (30 menit). Batal bila SL tersentuh dulu.
- **TP1** → tutup 50%, SL ke harga fill (breakeven), sisa ke TP2.

### 1.6 Aturan lain
- Jam sinyal: candle konfirmasi tutup di **02:00–11:00 NY** (London + NY), pasar buka.
- Maksimal **2 sinyal aktif** (PENDING/FILLED/TP1_HIT). Zona yang sama + arah sama tidak dipakai ulang
  selama sinyalnya masih aktif.
- Telegram: sinyal, update status, rekap harian ±05:00 WIB. (Peringatan kegagalan workflow tetap ada.)

## 2. Analisis risiko bug & pencegahan (wajib dijaga saat mengubah kode)

| # | Risiko | Pencegahan | Tes |
|---|---|---|---|
| 1 | Candle belum tutup dipakai (repaint) | `split_closed_live` berbasis timestamp; analisis hanya candle closed | test_core |
| 2 | API telat / siklus terlewat → sinyal basi | Validasi kirim: masih dalam 6 candle, belum terpicu, SL belum tersentuh, harga belum lewat entry | test_pipeline |
| 3 | Batas hari / DST salah | Hari trading 17:00 NY via zoneinfo; tes musim dingin & panas | test_core |
| 4 | Data dobel/tidak urut/kosong | `normalize_ohlc`; minimal jumlah candle | test_core |
| 5 | Swing dipakai sebelum terkonfirmasi | Swing menyimpan `confirmed_at`; hanya dipakai sesudahnya | test_analysis |
| 6 | Level dibentuk oleh candle setup itu sendiri | Sumber level wajib `formed_at` ≤ open formasi | test_analysis |
| 7 | Penggabungan level berantai | Lebar zona dibatasi | test_analysis |
| 8 | TP1 = zona entry sendiri | Zona yang disentuh & zona di antara SL–entry dikecualikan | test_strategy |
| 9 | Sentuhan dari masa depan | Sentuhan dihitung hanya sebelum waktu evaluasi | test_analysis |
| 10 | Bagi nol (doji) | Rumus perbandingan, tanpa pembagian body | test_analysis |
| 11 | Engulfing palsu | Syarat tegas warna, body, open/close | test_analysis |
| 12 | Candle mini | Range ≥ 0.5 ATR | test_analysis |
| 13 | ATR belum valid | Minimal 50 candle | test_pipeline |
| 14 | Satu candle → banyak sinyal | Satu sinyal per (candle, arah); prioritas setup | test_strategy |
| 15 | Urutan breakout/retest salah | Urutan waktu dicek; breakout gagal bila close kembali | test_strategy |
| 16 | Leg H1 belum selesai | Leg dari swing terkonfirmasi | test_analysis |
| 17 | Terpicu & SL di candle sama dihitung menang | Dihitung kalah; TP tidak dihitung di candle pemicu | test_execution |
| 18 | Gap melewati entry | Fill = harga terburuk (entry vs open) | test_execution |
| 19 | Masa berlaku meleset 1 candle | Batas waktu eksplisit `valid_until`; tes di batas | test_execution |
| 20 | Lupa spread | Semua aturan Bid/Ask di `trade_sim` | test_execution |
| 21 | SL terlalu tipis → RR palsu | Batas min/max SL | test_strategy |
| 22 | Batas 2 sinyal terlewati | Hitungan diperbarui sebelum tiap kirim | test_engine |
| 23 | Kirim lalu crash → dobel | State disimpan segera, tulis atomik | test_engine |
| 24 | Telegram gagal → kirim telat | Validasi ulang (#2) tiap siklus | test_engine |
| 25 | Dua runner bersamaan | concurrency + watchdog workflow | — |
| 26 | Kuota API | Cache M15/H1; ±200 request/hari | — |
| 27 | Satu error mematikan bot | Exception per siklus ditangkap, backoff | — |
| 28 | Backtest ≠ live | Fungsi strategi & lifecycle yang sama; tes paritas | test_engine |

## 3. Arsitektur

```
xaubot/config/        settings.toml + loader dataclass (kunci tak dikenal ditolak)
xaubot/core/          clock (NY/WIB, sesi, hari trading), candles (normalisasi, ATR, closed/live, resample)
xaubot/data/          klien Twelve Data (cache, retry, sensor rahasia)
xaubot/analysis/      swings, trend H1, levels S/R, patterns
xaubot/strategy/      models, setups (deteksi), planner (entry/SL/TP), pipeline (scan + validasi)
xaubot/execution/     trade_sim (Bid/Ask stop order), lifecycle (state, jurnal, rekap)
xaubot/notify/        telegram (pengirim aman), messages (template)
xaubot/runner/        engine (satu siklus), __main__ (relay / daemon / once)
backtest/             run.py (walk-forward), synthetic.py (data uji mekanik)
```
