#!/usr/bin/env bash
# 20-verify-wazuh.sh — bukti terukur untuk JS-05 Bukti 2A/2B.
# Mengumpulkan status layanan, port, kesehatan cluster indexer, dan versi paket,
# lalu menulis ringkasannya ke /root/js-05-evidence.txt (siap ditempel/difoto).
#
# Pakai: sudo bash 20-verify-wazuh.sh
set -uo pipefail

OUT="/root/js-05-evidence.txt"
INDEXER_IP="${INDEXER_IP:-127.0.0.1}"
PASSFILE="/root/wazuh-install-files/wazuh-passwords.txt"

say() { printf '\n\033[1m== %s ==\033[0m\n' "$*"; }

admin_pass() {
  local src=""
  if [[ -f "$PASSFILE" ]]; then
    src=$(cat "$PASSFILE")
  elif [[ -f /root/wazuh-install-files.tar ]]; then
    src=$(tar -O -xvf /root/wazuh-install-files.tar wazuh-install-files/wazuh-passwords.txt 2>/dev/null)
  fi
  printf '%s\n' "$src" | awk -F"'" "/indexer_username: 'admin'/{f=1;next} f&&/indexer_password:/{print \$2; exit}"
}

{
  echo "=== JS-05 SIEM verification ==="
  echo "host   : $(hostname)"
  echo "waktu  : $(date -Is)  ($(date +%Z))"
  echo "sistem : $( (lsb_release -ds 2>/dev/null) || grep PRETTY_NAME /etc/os-release | cut -d= -f2)"
  echo "kernel : $(uname -r)"
  echo "IP     : $(ip -4 -o addr show scope global | awk '{printf "%s ", $4}')"
  echo "gateway: $(ip -4 route show default | awk '{print $3; exit}')"
  echo
  echo "--- paket ---"
  dpkg-query -W -f='${Package} ${Version}\n' wazuh-manager wazuh-indexer wazuh-dashboard filebeat 2>/dev/null
  echo
  echo "--- layanan (systemctl is-active / is-enabled) ---"
  for s in wazuh-indexer wazuh-manager wazuh-dashboard filebeat; do
    printf '%-18s %-10s %s\n' "$s" "$(systemctl is-active "$s" 2>/dev/null)" "$(systemctl is-enabled "$s" 2>/dev/null)"
  done
  echo
  echo "--- port mendengarkan ---"
  ss -lntp 2>/dev/null | grep -E ':(443|1514|1515|55000|9200)\b' || echo "(tidak ada)"
  echo
  echo "--- manajer: wazuh-control status ---"
  /var/ossec/bin/wazuh-control status 2>/dev/null || echo "(perintah tidak tersedia)"
  echo
  echo "--- indexer: cluster health ---"
  PW=$(admin_pass)
  if [[ -n "${PW:-}" ]]; then
    curl -sk -u "admin:${PW}" "https://${INDEXER_IP}:9200/_cluster/health?pretty" || echo "(curl gagal: admin:$( echo "${PW}" | sed 's/./x/g') != diterima)"
  else
    echo "(kata sandi admin tidak ditemukan; jalankan: sudo tar -O -xvf /root/wazuh-install-files.tar wazuh-install-files/wazuh-passwords.txt)"
  fi
  echo
  echo "--- dashboard: HTTPS lokal ---"
  curl -sk -o /dev/null -w "%{url_effective} -> %{http_code}\n" "https://${INDEXER_IP}/" || true
  echo
  echo "--- RAM & disk ---"
  free -h | sed -n '1,2p'
  df -hT / /var 2>/dev/null | sed -n '1,4p'
} 2>&1 | tee "$OUT"

printf '\nRingkasan disimpan di %s\n' "$OUT"
printf 'Foto/tempel berkas ini untuk Bukti 2A; buka https://<IP> untuk Bukti 2B.\n'
