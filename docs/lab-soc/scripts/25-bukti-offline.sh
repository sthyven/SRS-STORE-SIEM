#!/usr/bin/env bash
# 25-bukti-offline.sh — ambil SEMUA bukti JS-05 tanpa internet di VM.
#
# Gunanya: kalau `curl -O https://raw.githubusercontent.com/...` di VM gagal
# (gejala paling khas: `sudo bash 20-verify-wazuh.sh` menjawab
# "No such file or directory"), berarti unduhan tidak pernah terjadi. Skrip ini
# tidak mengunduh apa pun, jadi tetap jalan di VM yang belum punya rute internet.
#
# Cara masuk ke VM tanpa internet (dari Windows, yang punya internet):
#   1. Buka URL raw skrip ini di browser Windows, Ctrl+A lalu Ctrl+C.
#   2. Di terminal VM, jalankan:  cat > /root/25.sh <<'EOF'
#      lalu paste (klik kanan / Ctrl+Shift+V), Enter, ketik EOF, Enter.
#   3. sudo bash /root/25.sh
#
# Keluaran: layar + /root/js-05-laporan-isi.txt (11 nilai untuk kolom [isi]).
set -uo pipefail

OUT="/root/js-05-laporan-isi.txt"
ALERTS="/var/ossec/logs/alerts/alerts.json"
NOTE="/root/js-05-alert-test.txt"

report() {
  echo "=== Bukti JS-05 (mode tanpa internet) ==="
  echo "waktu cetak : $(date -Is)  ($(date +%Z))"
  echo "host        : $(hostname 2>/dev/null || echo '?')"
  echo

  # --- nilai 1-3: Bukti 1A -----------------------------------------------
  dev=$(ip -4 route show default 2>/dev/null | awk '{print $5; exit}')
  line=""
  [[ -n "$dev" ]] && line=$(ip -4 -o addr show dev "$dev" scope global 2>/dev/null | awk '{print $2" "$4; exit}')
  if [[ -z "$line" ]]; then
    line=$(ip -4 -o addr show scope global 2>/dev/null \
      | awk '$2 != "lo" && $2 !~ /^(docker|veth|br-|virbr)/ {print $2" "$4; exit}')
  fi
  ipa=$(printf '%s\n' "$line" | awk '{print $2}')
  ifc=$(printf '%s\n' "$line" | awk '{print $1}')
  gw=$(ip -4 route show default 2>/dev/null | awk '{print $3; exit}')
  osrel=$( (. /etc/os-release 2>/dev/null && echo "${PRETTY_NAME:-unknown}") || echo unknown)
  vers=$(dpkg-query -W -f='${Package} ${Version} ' wazuh-manager wazuh-indexer wazuh-dashboard 2>/dev/null)

  echo "--- Bukti 1A ---"
  printf '%2s %-26s : %s\n' 1 "IP aktual"        "${ipa:-TIDAK ADA IP GLOBAL} (${ifc:-?}, gateway ${gw:-tidak ada})"
  printf '%2s %-26s : %s\n' 2 "Rilis & kernel"   "$osrel; kernel $(uname -r)"
  printf '%2s %-26s : %s\n' 3 "Versi paket Wazuh" "${vers:-BELUM TERPASANG}"
  echo

  # --- nilai 4-7: Bukti 2A/2B --------------------------------------------
  echo "--- Bukti 2A/2B ---"
  n=4
  for s in wazuh-manager wazuh-indexer wazuh-dashboard; do
    if dpkg-query -W -f='${Status}' "$s" 2>/dev/null | grep -q 'install ok installed'; then
      a=$(systemctl is-active "$s" 2>/dev/null); e=$(systemctl is-enabled "$s" 2>/dev/null)
      state="${a:-tidak dikenal} (${e:-?})"
    else
      state="TIDAK TERPASANG"
    fi
    printf '%2s %-26s : %s\n' "$n" "status $s" "$state"
    n=$((n+1))
  done
  local_code=$(curl -sk -o /dev/null -m 6 -w '%{http_code}' https://127.0.0.1/ 2>/dev/null | tr -dc '0-9')
  printf '%2s %-26s : %s\n' 7 "HTTPS dari host analis" \
    "DIISI DARI WINDOWS (55-check-host-access.sh) — dari dalam VM hanya ${local_code:-000}, bukan bukti akses host"
  echo

  # --- daemon & port (pelengkap Bukti 2A) --------------------------------
  echo "--- pelengkap Bukti 2A ---"
  if [[ -x /var/ossec/bin/wazuh-control ]]; then
    /var/ossec/bin/wazuh-control status 2>/dev/null | grep -Ev '^\s*$' || true
  else
    echo "(wazuh-control tidak ada — Wazuh manager belum terpasang)"
  fi
  ss -lntp 2>/dev/null | grep -E ':(443|1514|1515|55000|9200)\b' || echo "(tidak ada port Wazuh yang mendengarkan)"
  echo

  # --- nilai 8-11: Bukti 3 -----------------------------------------------
  echo "--- Bukti 3 ---"
  uji="(tidak ada $NOTE — jalankan 30-first-alert-test.sh dulu)"
  [[ -r "$NOTE" ]] && uji=$(tr '\n' ' ' <"$NOTE" | sed 's/  */ /g; s/ *$//')
  ts=""; rule=""; lvl=""; desc=""; loc=""; ag=""
  if [[ -r "$ALERTS" ]]; then
    pick() {
      if command -v python3 >/dev/null 2>&1; then
        python3 - "$ALERTS" <<'PY'
import json, sys
best = None
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    line = line.strip()
    if not line:
        continue
    try:
        a = json.loads(line)
    except Exception:
        continue
    r, ag = a.get("rule") or {}, a.get("agent") or {}
    if str(ag.get("id")) != "000":
        continue
    hay = ((a.get("location") or "") + " " + (r.get("description") or "")).lower()
    if not any(k in hay for k in ("auth", "sudo", "session", "pam", "login")):
        continue
    t = a.get("timestamp") or ""
    if best is None or t >= best[0]:
        best = (t, t, ag.get("id"), r.get("id"), r.get("level"), r.get("description"), a.get("location"))
if best:
    print("\t".join(str(x) for x in best[1:]))
PY
      else
        grep -F '"agent":{"id":"000"' "$ALERTS" 2>/dev/null | tail -1
      fi
    }
    IFS=$'\t' read -r ts ag rule lvl desc loc <<<"$(pick)"
  fi
  if [[ -n "$loc" ]]; then
    src="manager sendiri (agent.id ${ag:-000}), lokasi ${loc}"
  else
    src="BELUM ADA alert agent 000 di $ALERTS"
  fi
  printf '%2s %-26s : %s\n' 8  "waktu uji & zona waktu" "$uji"
  printf '%2s %-26s : %s\n' 9  "sumber log"             "$src"
  printf '%2s %-26s : %s\n' 10 "timestamp alert"        "${ts:-BELUM ADA}"
  printf '%2s %-26s : %s\n' 11 "rule ID"                "${rule:-BELUM ADA}${lvl:+ (level $lvl}${desc:+; $desc)}"
  echo

  # --- tambahan tabel kendala -------------------------------------------
  echo "--- tambahan ---"
  free -h 2>/dev/null | sed -n '1,2p'
  df -h 2>/dev/null | awk 'NR==1 || $6=="/" || $6=="/var"'
  mountpoint -q /var/lib/wazuh-indexer 2>/dev/null && echo "data indexer: /var/lib/wazuh-indexer (mount terpisah)" \
    || echo "data indexer: /var (belum dipisah)"
}

report 2>&1 | tee "$OUT"
printf '\nTersimpan: %s\n' "$OUT"
printf 'Isi kolom [isi #1]..[isi #11] di dokumen dengan nomor yang sama di atas.\n'
printf 'Nomor 7 hanya bisa dari Windows: bash 55-check-host-access.sh\n'
