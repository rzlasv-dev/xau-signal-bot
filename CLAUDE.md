# CLAUDE.md — XAU/USD Trend Pullback Bot

Dibaca otomatis setiap sesi. Spesifikasi & daftar risiko ada di **DESIGN.md** — itu sumber kebenaran.
Pemilik repo berkomunikasi dalam bahasa Indonesia sederhana; jelaskan istilah teknis.

## Aturan kerja
1. **Jaga strategi tetap sederhana.** Pemilik meminta filter sedikit. Filter baru hanya atas permintaan
   pemilik; perbarui DESIGN.md di commit yang sama.
2. **Candle yang belum tutup tidak boleh dianalisis.** Trend H1 hanya dari H1 yang sudah tutup.
3. **Live dan backtest memakai fungsi yang sama** (`Engine.cycle`, `scan`, `step`).
4. **Semua parameter di `xaubot/settings.toml`**, tidak ada angka ajaib di kode.
5. **Setiap perubahan logika disertai tes**; jalankan `python -m unittest discover -s tests -t .` sebelum commit.
   Workflow GitHub Actions juga menjalankan tes ini sebelum bot jalan.
6. Validasi perubahan strategi dengan `python -m backtest.run --csv-m5 ...` (data MT5 asli); data sintetis
   hanya uji mekanik.
7. Rahasia hanya dari environment/secrets/.env; tidak pernah di-commit atau dicetak ke log.
8. Kontrak dengan workflow jangan diubah tanpa mengubah workflow: perintah `python -m xaubot.runner --mode relay`,
   file `state.json`, file penanda `relay_parked`, nama secret `TWELVE_API_KEY`, `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`.
