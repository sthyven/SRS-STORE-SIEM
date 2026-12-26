#!/usr/bin/env bash
# 83-m3-syslog-negatif.sh — bukti C-6: syslog dari alamat asing harus ditolak.
#
# Jalankan di host yang BUKAN fw-core:
#   soc-ir   (10.10.11.20) -> lolos firewall, harus ditolak manager (allowed-ips)
#   cli-lnx  (10.10.13.30) -> ditolak firewall (OPT2 hanya 1514-1515)
# Skrip mengirim satu syslog bertanda unik lalu mencetak tandanya supaya mudah
# dicari di soc-siem.
#
# Pakai: bash 83-m3-syslog-negatif.sh [target] [port]
set -uo pipefail

TARGET="${1:-10.10.11.10}"
PORT="${2:-514}"
MARK="M3-NEGATIF-$(date +%s)"
SRC="$(hostname -I 2>/dev/null | awk '{print $1}')"

echo "pengirim : $(hostname) (${SRC:-?})"
echo "tujuan   : ${TARGET}:${PORT}/udp"
echo "marker   : ${MARK}"
echo

if ! command -v logger >/dev/null 2>&1; then
  echo "logger tidak ada; pakai: printf '<13>%s %s %s\\n' \"$(date +'%b %d %H:%M:%S')\" \"$(hostname)\" \"$MARK\" | nc -u -w1 $TARGET $PORT"
  exit 2
fi

logger -n "$TARGET" -P "$PORT" -d -t UJI-ASING "$MARK" && echo "terkirim (logger -d = datagram/UDP)." || echo "logger gagal mengirim."

cat <<EOF

Cek di soc-siem (dalam 10-30 detik):
  sudo grep -F "$MARK" /var/ossec/logs/ossec.log
  sudo grep -F "$MARK" /var/ossec/logs/alerts/alerts.json
  sudo grep -i "not allowed" /var/ossec/logs/ossec.log | tail -n 5

HASIL YANG DIHARAPKAN: marker TIDAK ada di alerts.json.
  - soc-ir  -> ossec.log memuat penolakan (allowed-ips hanya 10.10.11.1)
  - cli-lnx -> tidak ada apa pun di manager; paket diblok fw-core (Live View)
EOF
