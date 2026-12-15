# XAU Signal Bot — Trend Pullback

Bot sinyal **XAU/USD** ke **Telegram**: ikuti trend **H1**, masuk saat harga koreksi ke **EMA 20 M5**
lalu ada candle konfirmasi. Sinyal berupa **buy stop / sell stop** lengkap dengan SL, TP1, TP2. Data dari Twelve Data.

```
🟢 BUY STOP XAU/USD
Entry : 2647.15   SL : 2644.90 (-22 pips)
TP1   : 2650.53 (1:1.5R) → tutup 50%, SL ke entry
TP2   : 2653.90 (1:3.0R)
🧭 H1    : Uptrend (harga di atas EMA 50 H1 yang naik)
📐 Setup : Pullback ke EMA 20 M5 + candle konfirmasi
⏳ Order berlaku sampai 16 Dec 15:35 WIB
```

## Cara kerja (5 filter saja)
1. **Trend H1**: harga di atas EMA 50 H1 yang naik = cari BUY; di bawah EMA 50 yang turun = cari SELL; selain itu diam.
2. **Pullback**: harga turun (BUY) / naik (SELL) menyentuh EMA 20 M5.
3. **Konfirmasi**: candle M5 searah trend dan close kembali melewati EMA 20.
4. **SL masuk akal**: 0.5–3 ATR M5, minimal $1.50.
5. **Satu sinyal aktif** sekaligus, jadi arah tidak bolak-balik.

Order berlaku 30 menit. TP1 = 1.5R (tutup 50%, SL ke entry), TP2 = 3R. Hanya jam London + New York
(02:00–11:00 NY ≈ 14:00–23:00 WIB). Status tiap sinyal dilacak dan ada rekap harian ±05:00 WIB.

Detail & daftar risiko bug: [DESIGN.md](DESIGN.md). Semua parameter: `xaubot/settings.toml`.

## Menjalankan di GitHub Actions
1. Settings → Secrets and variables → Actions → **Secrets**: `TWELVE_API_KEY`, `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`.
2. Opsional **Variables**: `SPREAD_USD` (default 0.25), `SLIPPAGE_USD` (default 0.05).
3. Tab **Actions** → **XAU Signal Bot** → **Run workflow**.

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
python -m unittest discover -s tests -t .      # unit test
python -m xaubot.runner --mode once            # satu siklus nyata (butuh API key & token)
python -m backtest.run --self-test             # uji mekanik di data sintetis
python -m backtest.run --csv-m5 xauusd_m5.csv  # data MT5 asli (H1 dibuat dari M5)
```
Ekspor data MT5: chart XAUUSD M5 → File → Save As (CSV). Bila jam server broker bukan UTC, pakai `--tz-offset`.

> Sinyal adalah alat bantu analisa, bukan saran keuangan. Kelola risiko Anda sendiri.
