# CLAUDE.md — XAU/USD Price Action Signal Bot

Dibaca otomatis setiap sesi. Spesifikasi & analisis risiko bug ada di **DESIGN.md** — itu sumber kebenaran.
Pemilik repo berkomunikasi dalam bahasa Indonesia sederhana; jelaskan istilah teknis.

## Aturan kerja
1. **Teliti logika sebelum menulis kode.** Untuk setiap perubahan: cek dampaknya terhadap tabel risiko
   DESIGN.md §2, cari syarat yang saling bertentangan, lalu baru menulis kode. Risiko baru → tambahkan ke tabel.
2. **Ikuti spesifikasi DESIGN.md §1.** Perubahan strategi hanya atas permintaan pemilik; perbarui DESIGN.md
   di commit yang sama.
3. **Candle yang belum tutup tidak boleh dipakai untuk analisis.** Level/swing hanya dipakai setelah terbentuk.
4. **Live dan backtest memakai fungsi yang sama** (`scan`, `evaluate_signals`, `step_trade`).
5. **Semua parameter di `xaubot/config/settings.toml`**, tidak ada angka ajaib di kode.
6. **Setiap perubahan logika disertai tes**; jalankan `python -m unittest discover -s tests -t .` dan
   `ruff check .` sebelum commit. Tes engine memakai data & Telegram palsu: lolos tes ≠ bukti bot live jalan.
7. Validasi perubahan strategi dengan `python -m backtest.run` (data MT5 asli bila ada); data sintetis
   hanya uji mekanik.
8. Rahasia hanya dari environment/secrets/.env; tidak pernah di-commit atau dicetak ke log.
