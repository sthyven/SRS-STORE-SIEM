#!/usr/bin/env bash
# 55-check-host-access.sh — bukti bahwa dashboard Wazuh benar-benar terbuka dari
# desktop Windows (Bukti 2B / kolom [isi] nomor 7 di lembar laporan JS-05).
#
# Hanya MEMBACA: adapter host, rute, gateway, TCP 443, dan kode HTTPS.
# Tidak mengubah apa pun dan tidak perlu Administrator.
#
# Pakai (Git Bash di Windows):
#   bash 55-check-host-access.sh
#   SIEM_IP=10.10.11.10 bash 55-check-host-access.sh
#
# Kalau adapter VMnet11 belum ada, ikuti dulu panduan §6 Cara A:
#   VMware Workstation -> Edit -> Virtual Network Editor -> Change Settings (UAC)
#   -> VMnet11 -> centang "Connect a host virtual adapter to this network" -> Apply,
#   lalu beri host IP 10.10.11.50/24 (BUKAN 10.10.11.1 — itu milik fw-core).
set -uo pipefail

SIEM_IP="${SIEM_IP:-10.10.11.10}"
GW="${GW:-10.10.11.1}"
ADAPTER_MATCH="${ADAPTER_MATCH:-VMnet11}"
HOST_MATCH="${HOST_MATCH:-10\.10\.11\.}"

OK=0; BAD=0
say()  { printf '\n== %s ==\n' "$*"; }
pass() { printf '  OK      %s\n' "$*"; OK=$((OK+1)); }
fail() { printf '  MASALAH %s\n' "$*"; BAD=$((BAD+1)); }
info() { printf '          %s\n' "$*"; }

# Windows hanya ada di PATH saat skrip ini dijalankan dari Windows (bukan WSL).
command -v ipconfig >/dev/null 2>&1 || { echo "Jalankan skrip ini di Git Bash Windows, bukan di dalam WSL/VM."; exit 2; }
command -v curl >/dev/null 2>&1 || { echo "curl tidak ditemukan di PATH."; exit 2; }

say "1. Adapter host di zona SOC ($ADAPTER_MATCH)"
ADAPTER_BLOCK=$(ipconfig 2>/dev/null | tr -d '\r' | grep -i -A6 "^.*$ADAPTER_MATCH.*adapter")
if [[ -z "$ADAPTER_BLOCK" ]]; then
  fail "adapter '$ADAPTER_MATCH' tidak ada di Windows (UseAdapter = 0)."
  info "Aktifkan di Virtual Network Editor (butuh UAC) — panduan §6 Cara A."
else
  HOST_IP=$(printf '%s\n' "$ADAPTER_BLOCK" | grep -oE '([0-9]{1,3}\.){3}[0-9]{1,3}' | grep -E '^10\.10\.11\.' | head -1)
  if [[ -z "$HOST_IP" ]]; then
    fail "adapter ada tetapi tidak punya alamat 10.10.11.x (pakai 10.10.11.50/24)."
  elif [[ "$HOST_IP" == "$GW" ]]; then
    fail "alamat host $HOST_IP sama dengan gateway fw-core — konflik, ganti ke 10.10.11.50."
  else
    pass "adapter ada, alamat host $HOST_IP."
  fi
fi

say "2. Rute ke 10.10.11.0/24"
ROUTE_LINE=$(route print -4 2>/dev/null | tr -d '\r' | awk '$1 ~ /^10\.10\.11\.0$/ {print; exit}')
if [[ -n "$ROUTE_LINE" ]]; then
  pass "rute ada: $ROUTE_LINE"
else
  fail "tidak ada rute ke 10.10.11.0/24 — Windows tidak bisa mencapai zona SOC."
  info "Rute muncul sendiri setelah adapter VMnet11 diberi IP 10.10.11.50/24."
fi

say "3. Gateway fw-core ($GW)"
if ping -n 3 -w 1000 "$GW" 2>/dev/null | tr -d '\r' | grep -qE 'TTL='; then
  pass "gateway menjawab ping."
else
  fail "gateway tidak menjawab ping (fw-core mati, atau ICMP ditutup — cek konsol VMware)."
fi

say "4. Koneksi ke $SIEM_IP:443 dan HTTPS dari desktop (nilai untuk kolom [isi] nomor 7)"
# curl.exe Windows tidak mengenal /dev/null (exit 23); Git Bash butuh "NUL".
case "$(uname -s)" in
  MSYS*|MINGW*|CYGWIN*) NULL_OUT="NUL" ;;
  *) NULL_OUT="/dev/null" ;;
esac
RESP=$(curl -sk -o "$NULL_OUT" -m 12 --connect-timeout 6 -w '%{http_code}' "https://$SIEM_IP/" 2>/dev/null)
CURL_EXIT=$?
CODE=$(printf '%s' "$RESP" | tr -dc '0-9'); [[ -n "$CODE" ]] || CODE=000
TITLE=$(curl -sk -m 12 "https://$SIEM_IP/" 2>/dev/null | tr -d '\r' | grep -oiE '<title>[^<]*' | sed 's/<title>//I' | head -1)

case "$CURL_EXIT" in
  0)
    if [[ "$CODE" == "200" ]]; then
      pass "TCP 443 terbuka dan https://$SIEM_IP/ -> HTTP 200${TITLE:+ (judul: $TITLE)}"
      info "Nilai untuk laporan: 'https://$SIEM_IP - HTTP 200 dari host analis'."
      info "Lampirkan tangkapan layar bilah alamat + halaman login sebagai Bukti 2B."
    else
      fail "TCP 443 terbuka, tetapi HTTPS menjawab kode '$CODE' (bukan 200)."
      info "502/503 = dashboard belum siap (tunggu 1-2 menit lalu ulangi); 401/403 = aturan proxy."
    fi
    ;;
  7)
    fail "tidak bisa connect ke $SIEM_IP:443 (connection refused / tidak ada rute)."
    info "Cek: VM siem menyala? wazuh-dashboard aktif (systemctl is-active wazuh-dashboard)? aturan OPNsense mengizinkan host ini?"
    ;;
  28)
    fail "timeout saat connect ke $SIEM_IP:443."
    info "Biasanya jalur belum ada: adapter VMnet11 belum diberi IP, atau aturan firewall men-drop paket."
    ;;
  35|60)
    fail "TCP 443 tersambung tetapi TLS ditolak (curl exit $CURL_EXIT)."
    info "Coba buka https://$SIEM_IP/ di peramban dan terima sertifikat self-signed; bila tetap gagal, cek wazuh-dashboard."
    ;;
  *)
    fail "curl gagal (exit $CURL_EXIT) saat menguji https://$SIEM_IP/."
    ;;
esac

say "Ringkasan"
printf '  lulus: %d   masalah: %d\n' "$OK" "$BAD"
if [[ "$BAD" -eq 0 ]]; then
  echo "  Jalur host -> dashboard SIEM siap. Pakai hasil poin 5 untuk kolom [isi] nomor 7."
else
  echo "  Ikuti panduan §6 (Cara A: adapter host VMnet11; Cara B: lewat fw-core, lebih kuat sebagai bukti KM-1)."
fi
