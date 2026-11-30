# CLAUDE.md — Aturan Kerja Repo Bot Sinyal XAU/USD

File ini dibaca otomatis oleh Claude di setiap sesi. Isinya pelajaran dari bot generasi pertama
(`rzlasv-dev/Forex-multi-bot`). Patuhi semua aturan di bawah saat mengubah kode. Desain lengkap: DESIGN.md.
Pemilik repo berkomunikasi dalam bahasa Indonesia sederhana; jelaskan istilah teknis.

## 1. Ketelitian logika sinyal

1. **Jangan membangun rantai AND panjang.** Bot lama punya ±15 syarat wajib berurutan sehingga hampir
   tidak pernah ada sinyal. Syarat WAJIB hanya 4 (DESIGN.md §3.1). Konfluensi lain masuk sebagai **skor**
   (`strategy/scoring.py`), bukan gerbang. Menambah syarat wajib baru butuh alasan kuat + bukti backtest.
2. **Tidak ada syarat yang saling bertentangan.** Contoh kesalahan lama: setup wajib "segar ≤90 menit"
   tapi juga wajib "harga belum menyentuh zona", padahal emas biasanya retest dalam 1–2 candle.
   Setiap syarat baru dicek terhadap syarat yang sudah ada.
3. **Zero lookahead.** Strategi hanya membaca candle yang SUDAH tutup (`split_closed_live`, berbasis
   timestamp, bukan `iloc[:-1]`). Candle live hanya untuk invalidasi, harga sekarang, dan front-run.
   Swing/BOS dihitung bar-per-bar (`analyze_structure`): swing baru boleh dipakai setelah terkonfirmasi.
4. **Level likuiditas punya `formed_at`** dan hanya sah disapu oleh candle sesudahnya, dan hanya sekali
   (pool yang sudah diambil sebelumnya bukan likuiditas lagi).
5. **Bias dari candle closed.** Wick candle live tidak boleh membalik bias. Pembatalan karena bias hanya
   dari struktur 4H, dan tidak berlaku untuk sinyal yang sejak awal counter-4H.
6. **Masa hidup sinyal berbasis waktu (TTL) + rollover 17:00 NY**, bukan pergantian killzone.
7. **Harga = BID.** BUY terisi di ASK (BID + spread); SL & TP SELL dinilai di ASK. Spread/slippage dari config.
8. **Anti phantom fill.** Bar yang tutup sebelum sinyal dikirim tidak dihitung (`advance_signal`).
9. **RR dihitung dari entry realistis** (harga sekarang bila IN_ZONE), bukan harga ideal.
10. **Satu titik event = satu sinyal** (`origin_key`), walau leg yang sama punya beberapa FVG.
11. **Funnel**: setiap kandidat yang gagal dicatat alasannya satu kali; "ok" tidak boleh hilang dari statistik.

## 2. Ketelitian penulisan kode

1. **Live dan backtest memakai kode yang sama**: `scan()` untuk strategi, `evaluate_signals()` /
   `advance_signal()` / `step_trade()` untuk lifecycle. Dilarang menulis logika duplikat di backtester.
2. **Strategi murni**: tanpa I/O jaringan, deterministik, input DataFrame + Settings.
3. **Semua parameter di `xaubot/config/settings.toml`**; kunci tak dikenal ditolak loader.
4. **Tipe eksplisit**: dataclass (`Candidate`, `Plan`, `Setup`, `Pool`, ...). Record state = dict JSON.
5. **Setiap perubahan logika wajib disertai tes** (`python -m unittest discover -s tests -t .`) dan
   `ruff check .` bersih. Tes yang diubah harus dijelaskan alasannya.
   Tes engine memakai data & Telegram palsu: lolos tes ≠ bukti bot live berjalan (cek log Actions).
6. **Validasi perubahan strategi dengan backtest** (`python -m backtest.run`, idealnya data CSV MT5 asli),
   bandingkan jumlah sinyal + expectancy (R), bukan winrate saja. Data sintetis hanya uji mekanik.
7. **Telegram**: semua teks dinamis di-escape; potong aman ≤4096; retry; fallback plain-text.
8. **Rahasia** (API key, token) hanya dari environment/secrets/.env, disensor di log, tidak pernah di-commit.
9. Satu siklus yang error tidak boleh mematikan bot (runner menangkap exception dan mundur bertahap).

## 3. Operasional

1. GitHub Actions: relay `repository_dispatch` memakai **`GITHUB_TOKEN`** (`permissions: contents: write,
   actions: read`), bukan PAT. Cron hanya cadangan; watchdog mencegah dua runner.
2. Mode relay parkir saat akhir pekan (file `relay_parked`) dan dinyalakan cron Minggu 22:05 UTC.
3. State (`state.json`) disimpan ke cache + artifact di setiap akhir run, termasuk saat dibatalkan.
4. Kegagalan run/relay dikirim sebagai peringatan Telegram.
5. Mode daemon (Termux/VPS) memakai `Engine` yang sama dengan mode relay.
6. Repo private: kuota menit Actions terbatas; bot nonstop butuh ±25.000 menit/bulan.
