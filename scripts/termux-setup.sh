#!/data/data/com.termux/files/usr/bin/bash
# Instalasi bot di HP Android (Termux). Jalankan dari folder repo: bash scripts/termux-setup.sh
set -euo pipefail

echo "==> Memasang paket sistem (python, numpy, pandas dari repo Termux — lebih cepat dari pip)"
pkg update -y
pkg install -y python git tur-repo
pkg install -y python-numpy python-pandas || pip install numpy pandas
pip install "requests>=2.31,<3"

if [ ! -f .env ]; then
  cat > .env <<'EOF'
# Isi lalu simpan. File ini TIDAK ikut ke git.
TWELVE_API_KEY=
TELEGRAM_TOKEN=
TELEGRAM_CHAT_ID=
# Opsional
# MIN_GRADE=A
# SPREAD_USD=0.25
EOF
  echo "==> File .env dibuat. Isi API key & token Telegram: nano .env"
fi

mkdir -p ~/.termux/boot
cat > ~/.termux/boot/xau-signal-bot.sh <<EOF
#!/data/data/com.termux/files/usr/bin/bash
termux-wake-lock
cd "$(pwd)"
bash scripts/run-daemon.sh >> bot.log 2>&1
EOF
chmod +x ~/.termux/boot/xau-signal-bot.sh scripts/run-daemon.sh

cat <<'EOF'

Selesai. Langkah berikutnya:
  1. nano .env                      -> isi TWELVE_API_KEY, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID
  2. bash scripts/run-daemon.sh     -> jalankan bot (Ctrl+C untuk berhenti)
Agar tidak dimatikan Android:
  - Pengaturan > Aplikasi > Termux > Baterai > "Tidak dibatasi"
  - Pasang aplikasi Termux:Boot (F-Droid) agar bot otomatis jalan setelah HP restart
  - Biarkan HP dicas & terhubung internet
EOF
