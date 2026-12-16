#!/usr/bin/env bash
# 40-isi-laporan.sh — cetak nilai untuk SETIAP kolom [isi] di lembar laporan JS-05.
#
# Dokumen "JS-05 Milestone 2 Wazuh - Draf.docx" punya 11 kolom bertanda [isi]:
#   3 di Penjelasan Bagian 1 (IP aktual, rilis Ubuntu, versi paket Wazuh),
#   4 di Penjelasan Bagian 2 (status manager/indexer/dashboard + akses HTTPS dari host),
#   4 di Penjelasan Bagian 3 (waktu uji, IP sumber, timestamp alert, rule ID).
# Skrip ini mengumpulkan 10 di antaranya langsung dari VM (nomor 1-6, 8-11) dan
# mencatat nomor 7 (akses dari host) sebagai tugas satu perintah di Windows:
# 55-check-host-access.ps1.
#
# Pakai: sudo bash 40-isi-laporan.sh
# Hasil: tampil di layar + disimpan di /root/js-05-laporan-isi.txt
# Prasyarat: 20-verify-wazuh.sh dan 30-first-alert-test.sh sudah dijalankan
# (30 yang menghasilkan alert uji; tanpa itu nomor 8-11 akan kosong).
set -uo pipefail

OUT="/root/js-05-laporan-isi.txt"
ALERTS="/var/ossec/logs/alerts/alerts.json"
ALERT_NOTE="/root/js-05-alert-test.txt"
DATA_DIR="/var/lib/wazuh-indexer"

say() { printf '\n\033[1m== %s ==\033[0m\n' "$*"; }
field() { printf '%2s %-30s : %s\n' "$1" "$2" "${3:-}"; }
need_root() { [[ ${EUID:-$(id -u)} -eq 0 ]] || { echo "jalankan dengan sudo"; exit 1; }; }
need_root

NOW_LOCAL=$(date '+%Y-%m-%d %H:%M:%S %Z (%z)')

# --- nilai dasar -----------------------------------------------------------
HOSTNAME_S=$(hostname 2>/dev/null || echo "?")
# Antarmuka yang dipakai rute default lebih dulu; kalau tidak ada, ambil alamat
# global pertama selain loopback/docker/bridge.
DEF_DEV=$(ip -4 route show default 2>/dev/null | awk '{print $5; exit}')
IP_LINE=""
if [[ -n "${DEF_DEV:-}" ]]; then
  IP_LINE=$(ip -4 -o addr show dev "$DEF_DEV" scope global 2>/dev/null | awk '{print $2" "$4; exit}')
fi
if [[ -z "$IP_LINE" ]]; then
  IP_LINE=$(ip -4 -o addr show scope global 2>/dev/null \
    | awk '$2 != "lo" && $2 !~ /^(docker|veth|br-|virbr)/ {print $2" "$4; exit}')
fi
IP_ADDR=$(printf '%s\n' "$IP_LINE" | awk '{print $2}')
IP_DEV=$(printf '%s\n' "$IP_LINE" | awk '{print $1}')
GW=$(ip -4 route show default 2>/dev/null | awk '{print $3; exit}')
OS_REL=$( (lsb_release -ds 2>/dev/null) || (. /etc/os-release && echo "${PRETTY_NAME:-unknown}") )
KERNEL=$(uname -r)

pkg_ver() {
  dpkg-query -W -f='${Version}' "$1" 2>/dev/null | head -1
}
V_MGR=$(pkg_ver wazuh-manager)
V_IDX=$(pkg_ver wazuh-indexer)
V_DASH=$(pkg_ver wazuh-dashboard)
if [[ -n "$V_MGR" ]]; then
  SERIES=$(printf '%s' "$V_MGR" | grep -oE '^[0-9]+\.[0-9]+' || true)
  VERS_SUMMARY="manager ${V_MGR}, indexer ${V_IDX:-tidak ada}, dashboard ${V_DASH:-tidak ada} (seri ${SERIES:-?})"
else
  VERS_SUMMARY="BELUM TERPASANG (jalankan 10-install-wazuh-aio.sh)"
fi

svc_state() {
  local s="$1" a e
  a=$(systemctl is-active "$s" 2>/dev/null || true)
  e=$(systemctl is-enabled "$s" 2>/dev/null || true)
  printf '%s (%s)' "${a:-tidak dikenal}" "${e:-?}"
}
S_MGR=$(svc_state wazuh-manager)
S_IDX=$(svc_state wazuh-indexer)
S_DASH=$(svc_state wazuh-dashboard)

# HTTPS dari dalam VM (pembanding, bukan bukti akses dari host)
CODE_LOCAL=$(curl -sk -o /dev/null -m 8 -w '%{http_code}' "https://127.0.0.1/" 2>/dev/null || true)
CODE_LOCAL=$(printf '%s' "${CODE_LOCAL:-}" | tr -dc '0-9')
[[ -n "$CODE_LOCAL" ]] || CODE_LOCAL="000"

# Ruang data indexer
if mountpoint -q "$DATA_DIR" 2>/dev/null; then
  DATA_FREE=$(df -BG --output=avail "$DATA_DIR" 2>/dev/null | tail -1 | tr -d ' ')
  DATA_WHERE="$DATA_DIR (mount terpisah)"
else
  DATA_FREE=$(df -BG --output=avail /var 2>/dev/null | tail -1 | tr -d ' ')
  DATA_WHERE="/var (belum dipisah)"
fi

# --- keterangan uji alert --------------------------------------------------
TEST_LINE="(tidak ada /root/js-05-alert-test.txt — jalankan 30-first-alert-test.sh)"
if [[ -r "$ALERT_NOTE" ]]; then
  TEST_LINE=$(tr '\n' ' ' <"$ALERT_NOTE" | sed 's/  */ /g; s/ $//')
fi

# --- alert terakhir yang relevan (agent 000, auth/sudo) --------------------
ALERT_TSV=""
if [[ -r "$ALERTS" ]]; then
  ALERT_TSV=$(python3 - "$ALERTS" <<'PY' 2>/dev/null
import json, sys
path = sys.argv[1]
best = None
with open(path, encoding="utf-8", errors="replace") as fh:
    for line in fh:
        line = line.strip()
        if not line:
            continue
        try:
            a = json.loads(line)
        except Exception:
            continue
        r = a.get("rule") or {}
        ag = a.get("agent") or {}
        loc = a.get("location") or ""
        desc = (r.get("description") or "")
        if str(ag.get("id")) != "000":
            continue
        hay = (loc + " " + desc).lower()
        if not any(k in hay for k in ("auth", "sudo", "session", "pam", "login")):
            continue
        try:
            lvl = int(r.get("level") or 0)
        except Exception:
            lvl = 0
        ts = a.get("timestamp") or ""
        cand = (ts, ts, ag.get("id"), r.get("id"), lvl, desc, loc)
        if best is None or ts >= best[0]:
            best = cand
if best:
    print("\t".join(str(x) for x in best[1:]))
PY
)
fi

ALERT_TS=$(printf '%s' "$ALERT_TSV" | cut -f1)
ALERT_AG=$(printf '%s' "$ALERT_TSV" | cut -f2)
ALERT_RULE=$(printf '%s' "$ALERT_TSV" | cut -f3)
ALERT_LVL=$(printf '%s' "$ALERT_TSV" | cut -f4)
ALERT_DESC=$(printf '%s' "$ALERT_TSV" | cut -f5)
ALERT_LOC=$(printf '%s' "$ALERT_TSV" | cut -f6)

if [[ -z "$ALERT_TS" ]]; then
  ALERT_TS="(belum ada alert agent 000 di $ALERTS — jalankan 30-first-alert-test.sh 3)"
  ALERT_RULE="(belum ada)"
  ALERT_LOC="(belum ada)"
  ALERT_SRC="(belum ada)"
else
  ALERT_SRC="manager sendiri (agent.id ${ALERT_AG}), lokasi ${ALERT_LOC}"
fi

# --- cetak + simpan --------------------------------------------------------
emit() {
  {
    echo "=== Isi lembar laporan JS-05 ==="
    echo "Dicetak : $NOW_LOCAL"
    echo "Host    : $HOSTNAME_S"
    echo
    echo "--- Penjelasan Bagian 1 (Bukti 1A) ---"
    field 1 "IP aktual" "$IP_ADDR ($IP_DEV, gateway $GW)"
    field 2 "Rilis Ubuntu" "$OS_REL; kernel $KERNEL"
    field 3 "Versi paket Wazuh" "$VERS_SUMMARY"
    echo
    echo "--- Penjelasan Bagian 2 (Bukti 2A/2B) ---"
    field 4 "Status wazuh-manager" "$S_MGR"
    field 5 "Status wazuh-indexer" "$S_IDX"
    field 6 "Status wazuh-dashboard" "$S_DASH"
    field 7 "Akses HTTPS dari host analis" "ISI DARI WINDOWS: jalankan 55-check-host-access.ps1 (http ${CODE_LOCAL} bila diuji dari dalam VM, bukan bukti akses host)"
    echo
    echo "--- Penjelasan Bagian 3 (Bukti 3) ---"
    field 8 "Waktu uji & zona waktu" "$TEST_LINE"
    field 9 "IP sumber / sumber log" "$ALERT_SRC"
    field 10 "Timestamp alert" "${ALERT_TS:-}"
    field 11 "Rule ID" "${ALERT_RULE:-} (level ${ALERT_LVL:-?}; ${ALERT_DESC:-tanpa deskripsi})"
    echo
    echo "--- Tambahan untuk tabel kendala (tidak wajib) ---"
    field "-" "Hostname VM" "$HOSTNAME_S"
    field "-" "Ruang data indexer" "$DATA_WHERE, bebas ${DATA_FREE:-?}"
    field "-" "Alert terakhir (agent 000)" "${ALERT_TS:-tidak ada} rule ${ALERT_RULE:-?} ${ALERT_DESC:-}"
  } | tee "$OUT"
  printf '\nTersimpan: %s\n' "$OUT"
  printf 'Cara pakai: ganti tiap [isi] di dokumen dengan nomor yang sama di atas.\n'
  printf 'Nomor 7 hanya bisa diisi dari Windows (skrip 55), bukan dari dalam VM.\n'
}

emit
