#!/usr/bin/env bash
# Menjalankan bot nonstop (Termux / VPS). Membaca rahasia dari .env, restart otomatis bila proses mati.
set -uo pipefail
cd "$(dirname "$0")/.."

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi
command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock

export GITHUB_EVENT_NAME=manual
while true; do
  python -m xaubot.runner --mode daemon
  echo "$(date) bot keluar (kode $?), restart dalam 30 detik..." >&2
  sleep 30
done
