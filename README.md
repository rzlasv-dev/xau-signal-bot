# XAU Signal Bot (Generasi 2)

Bot sinyal **XAU/USD** berbasis konsep ICT yang mengirim **limit order siap pakai** (entry, SL, TP1, TP2)
ke Telegram, lengkap dengan **skor konfluensi** dan alasannya. Data dari Twelve Data.

```
🟢 BUY LIMIT XAU/USD · 🔵 Grade A (65/100)
Entry : 2597.13      SL : 2591.74 (-54 pips)
TP1   : 2610.81 (1:2.5R · Fib -0.272)
TP2   : 2615.65 (1:3.4R · Fib -0.618)
🧭 Sweep PDL → displacement FVG → CISD
📊 Konfluensi: ＋ Searah struktur 4H (+20) ＋ Sweep PDL (+15) ＋ FVG di OTE (+15) ...
```

## Cara kerja singkat
1. **4 syarat wajib**: sweep likuiditas (PDH/PDL, Asia, London, EQH/EQL, swing) atau BOS → candle
   displacement dengan FVG → structure shift (CISD/MSS) → rencana trade valid (SL wajar, RR ≥ 1.5).
2. **Skor 0–100** dari konfluensi (searah 4H/1H, discount/premium, OTE, order block, PD array HTF,
   Silver Bullet, ...). Grade A+ ≥ 75, A ≥ 60, B ≥ 45.
3. Hanya mencari setup di **killzone London (14:00–17:00 WIB)** dan **New York (19:00–23:00 WIB)**
   (jam WIB bergeser 1 jam saat musim panas AS).
4. Melacak setiap sinyal: terisi, TP1 (tutup 50% + BE), TP2, SL, batal, kedaluwarsa — dengan biaya
   spread & slippage broker. Rekap harian ~05:00 WIB.

Detail lengkap: [DESIGN.md](DESIGN.md). Aturan pengembangan: [CLAUDE.md](CLAUDE.md).

## Mengatur jumlah sinyal
Set variabel `MIN_GRADE` (GitHub: Settings → Secrets and variables → Actions → **Variables**):
- `B` (default): paling banyak sinyal
- `A`: lebih selektif
- `A+`: hanya setup terbaik

Parameter lain ada di `xaubot/config/settings.toml`.

## Menjalankan di GitHub Actions
1. Settings → Secrets and variables → Actions → **Secrets**: `TWELVE_API_KEY`, `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`.
2. Opsional **Variables**: `MIN_GRADE`, `SPREAD_USD` (default 0.25), `SLIPPAGE_USD` (default 0.05).
3. Tab **Actions** → **XAU Signal Bot** → **Run workflow**.

Bot berjalan estafet 5,5 jam per run, otomatis menyambung run berikutnya, parkir saat akhir pekan,
dan menyala lagi Minggu malam. Bila ada kegagalan, peringatan dikirim ke Telegram.

> ⚠️ **Kuota menit**: repo **public** = menit Actions gratis tanpa batas. Repo **private** dengan akun
> gratis hanya 2.000 menit/bulan, sedangkan bot butuh ±25.000 menit/bulan. Untuk repo private gunakan
> mode Termux/VPS di bawah, atau jadikan repo public (secrets tetap aman, tapi kode terlihat publik).

## Menjalankan di HP Android (Termux) atau VPS
```bash
pkg install git -y            # Termux saja
git clone https://github.com/rzlasv-dev/xau-signal-bot && cd xau-signal-bot
bash scripts/termux-setup.sh  # Termux (VPS: pip install -r requirements.txt)
nano .env                     # isi TWELVE_API_KEY, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID
bash scripts/run-daemon.sh    # jalan terus, restart otomatis bila error
```
Di Android: matikan optimasi baterai untuk Termux, biarkan HP dicas & online. Pasang **Termux:Boot**
agar bot otomatis jalan setelah HP restart.

## Uji & backtest
```bash
pip install -r requirements.txt
python -m unittest discover -s tests -t .      # unit test
python -m xaubot.runner --mode once             # satu siklus nyata (butuh API key & token)
python -m backtest.run --self-test              # uji mekanik di data sintetis
python -m backtest.run --csv-15m m15.csv --csv-5m m5.csv --min-grade A   # data MT5 asli
```
Ekspor data dari MT5: buka chart XAUUSD M15/M5 → File → Save As (CSV), atau Tools → History Center.
Backtest memakai kode strategi & lifecycle yang **sama** dengan bot live.

> Sinyal ini alat bantu analisa, bukan saran keuangan. Selalu kelola risiko sendiri.
