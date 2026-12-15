# DESIGN.md — XAU/USD Trend Pullback Bot (versi 4, ditulis ulang 15 Des 2026)

Versi sebelumnya (price action + level S/R) punya terlalu banyak filter: sejak 1 Des hanya 13 sinyal,
sebagian besar pola gugur karena "tanpa level S/R" atau "terhalang level", dan saat H1 sideways arah
sinyal bolak-balik. Versi ini ditulis ulang dari nol dengan strategi trend-following yang umum dipakai
(EMA trend + pullback) dan hanya **5 filter**. Semua angka ada di `xaubot/settings.toml`.
Konvensi harga: data Twelve Data = **BID**; ASK = BID + spread.

## 1. Strategi

| # | Filter | Aturan (BUY; SELL = cermin) |
|---|---|---|
| 1 | Trend H1 | Close H1 terakhir > EMA 50 H1, dan EMA 50 sekarang > EMA 50 tiga candle H1 sebelumnya. Bila tidak UP/DOWN jelas → tidak trading. |
| 2 | Pullback | Low candle konfirmasi atau 3 candle sebelumnya ≤ EMA 20 M5 + 0.2 ATR M5. |
| 3 | Konfirmasi | Candle M5 bullish, close > EMA 20 M5, body ≥ 30% range. |
| 4 | Ukuran SL | Jarak entry–SL 0.5–3.0 ATR M5 dan minimal $1.50. |
| 5 | Satu sinyal aktif | Sinyal baru hanya bila tidak ada sinyal PENDING/FILLED/TP1. |

Jam sinyal: candle konfirmasi dibuka **02:00–11:00 NY** (London + New York), pasar buka, bukan jeda 17:00 NY.

### Rencana trade
- **Buy stop** (ASK) = high candle konfirmasi + spread. **Sell stop** (BID) = low candle konfirmasi.
- **SL buy** (BID) = low terendah 5 candle terakhir − 0.1 ATR. **SL sell** (ASK) = high tertinggi 5 candle + 0.1 ATR + spread.
- **TP1** = 1.5R → tutup 50%, SL pindah ke harga fill. **TP2** = 3R.
- Order berlaku 6 candle M5 (30 menit). Batal bila SL tersentuh sebelum terpicu.
- Sebelum dikirim, sinyal dicek ulang: belum kedaluwarsa, belum terpicu, SL belum tersentuh.

## 2. Hal yang wajib dijaga saat mengubah kode

| # | Risiko | Pencegahan | Tes |
|---|---|---|---|
| 1 | Candle belum tutup dipakai (repaint) | `split_closed_live` berbasis timestamp | test_core |
| 2 | Trend H1 memakai masa depan | Trend dihitung dari H1 yang sudah tutup saat candle konfirmasi tutup | test_strategy |
| 3 | Sinyal basi karena siklus terlewat | `still_valid` sebelum kirim | test_strategy |
| 4 | Batas hari / DST salah | Hari trading 17:00 NY via zoneinfo | test_core |
| 5 | Terpicu & SL di candle sama dihitung menang | Dihitung kalah; TP tidak dihitung di candle pemicu | test_trade |
| 6 | Gap melewati entry | Fill = harga open yang lebih buruk + slippage | test_trade |
| 7 | Lupa spread | BUY terpicu di ASK, SL/TP SELL dinilai di ASK | test_trade, test_strategy |
| 8 | Kirim lalu crash → sinyal dobel | State disimpan segera setelah kirim, tulis atomik | test_engine |
| 9 | Lebih dari 1 sinyal aktif | Jumlah sinyal aktif dihitung ulang sebelum tiap kirim | test_engine |
| 10 | State lama tidak cocok | Versi state 3; versi lain diabaikan (mulai bersih) | test_engine |
| 11 | Rahasia bocor di log | `redact` di semua log HTTP | — |

## 3. Batasan yang diketahui
- Backtest sintetis hanya menguji mekanik. Kualitas strategi wajib dicek dengan data MT5 asli
  (`python -m backtest.run --csv-m5 file.csv`). Tidak ada jaminan profit.
- Kuota Twelve Data gratis: ±1 request M5 tiap 5 menit di jam sesi + H1 tiap 15 menit.
