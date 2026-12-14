#!/usr/bin/env bash
# 10-install-wazuh-aio.sh — pasang Wazuh 4.9 all-in-one (indexer + manager + dashboard)
# di VM SIEM milik lab SOC (10.10.11.10).
#
# Pakai:  sudo bash 10-install-wazuh-aio.sh
# Log  :  /root/js-05-install-<tanggal>.log
#
# Skrip ini tidak mengubah jaringan, tidak menghapus data, dan tidak menyentuh
# konfigurasi firewall. Ia hanya: cek prasyarat -> unduh installer resmi Wazuh ->
# jalankan `wazuh-install.sh -a` -> ringkas hasilnya.
set -euo pipefail

EXPECTED_IP="${EXPECTED_IP:-10.10.11.10}"
EXPECTED_GW="${EXPECTED_GW:-10.10.11.1}"
LOG="/root/js-05-install-$(date +%Y%m%d-%H%M).log"
exec > >(tee -a "$LOG") 2>&1

say() { printf '\n\033[1m== %s ==\033[0m\n' "$*"; }
die() { printf '\n\033[31mGAGAL: %s\033[0m\n' "$*"; exit 1; }

[[ ${EUID} -eq 0 ]] || die "jalankan dengan sudo: sudo bash $0"

say "0/6 Catat identitas sistem (dipakai untuk Bukti 1A di laporan)"
hostnamectl 2>/dev/null | sed -n '1,6p' || true
(lsb_release -ds 2>/dev/null || grep PRETTY_NAME /etc/os-release | cut -d= -f2) || true
echo "kernel : $(uname -r)"
echo "waktu  : $(date -Is)  ($(date +%Z))"

say "1/6 Cek IP dan rute"
ip -br addr show
echo "--- rute default ---"
ip -4 route show default || die "tidak ada rute default; atur IP dulu (lihat panduan langkah 1)"
ADDRS=$(ip -4 -o addr show scope global | awk '{print $4}')
echo "$ADDRS" | grep -qx "${EXPECTED_IP}/24" \
  || echo "PERINGATAN: ${EXPECTED_IP}/24 tidak ditemukan pada antarmuka mana pun (yang ada: $(echo $ADDRS | tr '\n' ' '))."
GW=$(ip -4 route show default | awk '{print $3; exit}')
[[ "$GW" == "$EXPECTED_GW" ]] || echo "PERINGATAN: gateway default '$GW', rencana lab '$EXPECTED_GW'."

say "2/6 Cek sumber daya"
awk '/MemTotal/{printf "RAM    : %.1f GiB\n", $2/1048576}' /proc/meminfo
echo "vCPU   : $(nproc)"
df -hT / /var 2>/dev/null | sed -n '1,4p'
FREE_GB=$(df -BG --output=avail /var | tail -1 | tr -dc '0-9')
echo "Kosong di /var: ${FREE_GB} GB"
if [[ -n "${FREE_GB}" && "${FREE_GB}" -lt 20 ]]; then
  die "ruang /var < 20 GB. Indexer akan penuh. Tambahkan disk 60 GB dulu (panduan langkah 2)."
fi
# Pastikan /var menampung data indexer, bukan hanya root kecil.
if [[ "$(df --output=target /var | tail -1)" == "/var" && "${FREE_GB}" -lt 40 ]]; then
  echo "CATATAN: /var terpisah dan hanya ${FREE_GB} GB — cukup untuk lab kecil, pantau terus."
fi

say "3/6 Cek DNS dan akses repositori Wazuh"
getent hosts packages.wazuh.com >/dev/null || die "DNS gagal. Set DNS ke ${EXPECTED_GW} (Unbound di fw-core) lalu ulangi."
curl -sSI --max-time 15 https://packages.wazuh.com/4.9/wazuh-install.sh | sed -n '1,3p' \
  || die "tidak bisa menghubungi packages.wazuh.com — cek rute/NAT fw-core."

say "4/6 Status paket Wazuh yang sudah ada"
if dpkg-query -W -f='${Package} ${Version}\n' wazuh-manager wazuh-indexer wazuh-dashboard 2>/dev/null; then
  echo "Sudah ada paket Wazuh. Skrip berhenti supaya tidak menimpa instalasi."
  echo "Untuk memasang ulang: sudo bash wazuh-install.sh -u (uninstall) lalu jalankan skrip ini lagi."
  exit 0
else
  echo "belum ada paket Wazuh — lanjut instalasi."
fi

say "5/6 Unduh dan jalankan installer resmi (wazuh-install.sh -a)"
cd /root
curl -sSO https://packages.wazuh.com/4.9/wazuh-install.sh
bash ./wazuh-install.sh -a

say "6/6 Ringkasan"
dpkg-query -W -f='${Package} ${Version}\n' wazuh-manager wazuh-indexer wazuh-dashboard filebeat 2>/dev/null || true
for s in wazuh-indexer wazuh-manager wazuh-dashboard; do
  printf '%-18s %s\n' "$s" "$(systemctl is-active "$s" 2>/dev/null || true)"
done
echo
if [[ -f /root/wazuh-install-files.tar ]]; then
  echo "Kredensial dashboard (blok 'indexer_username: admin'):"
  tar -O -xvf /root/wazuh-install-files.tar wazuh-install-files/wazuh-passwords.txt 2>/dev/null \
    | grep -A1 "indexer_username: 'admin'" || true
  echo
  echo "Semua kata sandi: tar -O -xvf /root/wazuh-install-files.tar wazuh-install-files/wazuh-passwords.txt"
fi
echo "URL dashboard: https://${EXPECTED_IP}  (sertifikat self-signed: terima pengecualian)"
echo "Log lengkap  : ${LOG}"
echo
echo "Langkah berikutnya: bash 20-verify-wazuh.sh"
