#!/usr/bin/env bash
# 84-m3-retensi.sh — bukti C-5: kebijakan retensi indeks + data tertua + kapasitas.
# Jalankan di soc-siem sebagai root (membaca kata sandi admin dari berkas installer).
#
# Pakai: sudo bash 84-m3-retensi.sh
set -uo pipefail

CACERT=/etc/filebeat/certs/root-ca.pem
PASSFILE=/root/wazuh-install-files/wazuh-passwords.txt
TARBALL=/root/wazuh-install-files.tar

admin_pass() {
  local src=""
  if [[ -f "$PASSFILE" ]]; then
    src=$(cat "$PASSFILE")
  elif [[ -f "$TARBALL" ]]; then
    src=$(tar -O -xvf "$TARBALL" wazuh-install-files/wazuh-passwords.txt 2>/dev/null)
  fi
  printf '%s\n' "$src" | awk -F"'" "/indexer_username: 'admin'/{f=1;next} f&&/indexer_password:/{print \$2; exit}"
}

PW=$(admin_pass)
if [[ -z "${PW:-}" ]]; then
  echo "kata sandi admin indexer tidak ditemukan (cek /root/wazuh-install-files)." >&2
  exit 1
fi

q() { curl -s --cacert "$CACERT" -u "admin:$PW" "$@"; }

echo "=== retensi M3 — $(date -Is) ==="
echo "-- policy ISM --"
q "https://127.0.0.1:9200/_plugins/_ism/policies?pretty" | head -n 60
echo
echo "-- indeks alert (urut creation.date) --"
q "https://127.0.0.1:9200/_cat/indices/wazuh-alerts-*?v&h=index,creation.date,creation.date.string,docs.count,pri.store.size&s=creation.date" || true
echo
echo "-- dokumen tertua yang masih bisa dicari --"
q "https://127.0.0.1:9200/wazuh-alerts-*/_search?size=1&sort=timestamp:asc&pretty" \
  | grep -E '"timestamp"|"_index"' | head -n 4 || true
echo
echo "-- kapasitas --"
du -sh /var/lib/wazuh-indexer 2>/dev/null || true
df -h / /var 2>/dev/null | sed 's/^/    /'
