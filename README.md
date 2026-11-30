# XAU Signal Bot — Price Action

Bot sinyal **XAU/USD** berbasis **price action klasik**: arah dari trend **H1**, entry dari candle
konfirmasi **M5** di level support/resistance. Sinyal dikirim ke **Telegram** sebagai **buy stop / sell stop**
lengkap dengan SL, TP1, dan TP2. Data dari Twelve Data.

```
🟢 BUY STOP XAU/USD
Entry : 2647.15   SL : 2644.90 (-23 pips)
TP1   : 2652.00 (1:2.2R · H1_SWING)
TP2   : 2656.00 (1:3.9R · PDH)
📐 Setup : Pullback searah trend · Pin bar
📍 Level : PDL+M15_SWING 2645.00–2645.40
🧭 H1    : Uptrend (HH/HL)
⏳ Order berlaku sampai 01 Dec 15:35 WIB
```

## Cara kerja singkat
1. **Trend H1**: uptrend bila higher high + higher low, downtrend bila lower high + lower low.
2. **Level S/R**: swing H1 yang sudah teruji 2×, high/low hari & minggu sebelumnya, open hari ini, swing M15.
3. **Setup M5** (pin bar / engulfing di level):
   - **Breakout + retest** dan **Pullback**: hanya searah trend H1.
   - **Rejection**: searah trend H1; saat H1 sideways boleh dua arah.
4. **Order**: stop order menembus candle konfirmasi, berlaku 30 menit. SL di balik ekor candle.
   TP1 = level berikutnya (min 1:1.5) atau 2R; TP2 = level setelahnya. TP1 → tutup 50% & SL ke entry.
5. Hanya jam **London + New York** (02:00–11:00 NY ≈ 14:00–23:00 WIB), maksimal 2 sinyal aktif.
6. Status setiap sinyal dilacak (terpicu, TP1, TP2, SL, batal, kedaluwarsa) dengan biaya spread & slippage.
   Rekap harian ±05:00 WIB.

Spesifikasi lengkap & analisis risiko bug: [DESIGN.md](DESIGN.md). Parameter: `xaubot/config/settings.toml`.

## Menjalankan di GitHub Actions
1. Settings → Secrets and variables → Actions → **Secrets**: `TWELVE_API_KEY`, `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`.
2. Opsional **Variables**: `SPREAD_USD` (default 0.25), `SLIPPAGE_USD` (default 0.05).
3. Tab **Actions** → **XAU Signal Bot** → **Run workflow**.

Bot berjalan estafet 5,5 jam per run (repo public = menit Actions gratis), parkir saat akhir pekan dan
menyala lagi Minggu malam. Bila run gagal, peringatan dikirim ke Telegram.

## Menjalankan di HP (Termux) atau VPS
```bash
git clone https://github.com/rzlasv-dev/xau-signal-bot && cd xau-signal-bot
bash scripts/termux-setup.sh   # Termux (VPS: pip install -r requirements.txt)
nano .env                      # isi TWELVE_API_KEY, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID
bash scripts/run-daemon.sh     # jalan terus, restart otomatis
```

## Uji & backtest
```bash
pip install -r requirements.txt
python -m unittest discover -s tests -t .     # unit test
python -m xaubot.runner --mode once            # satu siklus nyata (butuh API key & token)
python -m backtest.run --self-test             # uji mekanik di data sintetis
python -m backtest.run --csv-m5 xauusd_m5.csv  # data MT5 asli (M15/H1 diturunkan dari M5)
```
Ekspor data MT5: chart XAUUSD M5 → File → Save As (CSV). Bila jam server broker bukan UTC, pakai `--tz-offset`.
Backtest menjalankan **engine yang sama** dengan bot live.

> Sinyal adalah alat bantu analisa, bukan saran keuangan. Kelola risiko Anda sendiri.
