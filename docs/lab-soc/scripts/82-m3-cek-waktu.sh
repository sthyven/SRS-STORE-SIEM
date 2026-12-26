#!/usr/bin/env bash
# 82-m3-cek-waktu.sh — bukti C-4: jam seragam (selisih antar host <= 2 detik).
#
# Jalankan di SETIAP host Linux (soc-siem, cli-lnx, srv-web, soc-ir, atk-kali).
# Catat baris "epoch=" dari tiap host; selisih epoch terbesar harus <= 2.
# Windows: w32tm /query /status  lalu  (Get-Date).ToUniversalTime() - as string.
#
# Pakai: bash 82-m3-cek-waktu.sh
set -uo pipefail

echo "host      : $(hostname)"
echo "epoch     : $(date -u +%s)"
echo "utc       : $(date -u +%FT%TZ)"
echo "waktu lokal: $(date +'%F %T %Z')"
tz=$(timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null || echo '?')
echo "timezone  : $tz   (harus Asia/Jakarta untuk semua host lab)"

if command -v timedatectl >/dev/null 2>&1; then
  timedatectl 2>/dev/null | grep -E 'synchronized|NTP service|RTC in local' | sed 's/^/            /' || true
fi

if command -v chronyc >/dev/null 2>&1; then
  echo "-- chrony --"
  chronyc tracking 2>/dev/null | grep -E 'Reference ID|System time|Last offset' || true
  chronyc sources 2>/dev/null | tail -n +3 | head -5 || true
elif command -v ntpq >/dev/null 2>&1; then
  ntpq -p 2>/dev/null | head -6 || true
else
  echo "(chrony/ntp tidak terpasang — cek 'timedatectl' saja)"
fi
