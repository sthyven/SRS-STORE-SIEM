#!/usr/bin/env bash
# 30-first-alert-test.sh — menghasilkan satu alert asli di SIEM dari gagal autentikasi
# lokal (sudo), lalu menampilkan alert yang benar-benar muncul di alerts.json.
#
# Kenapa lokal: menurut JS-05, jangan melonggarkan firewall atau menyalakan login
# password SSH hanya untuk uji. Manager Wazuh memantau /var/log/auth.log di host-nya
# sendiri (agent.id 000), jadi kegagalan sudo sah sebagai sumber log.
#
# Pakai: sudo bash 30-first-alert-test.sh [jumlah_percobaan]
set -uo pipefail

N="${1:-3}"
# alerts.json memakai zona waktu manager (mis. +0700), jadi pembanding dibuat dalam
# waktu lokal. UTC hanya dicatat untuk laporan.
START_LOCAL=$(date +%Y-%m-%dT%H:%M:%S)
START_UTC=$(date -u +%Y-%m-%dT%H:%M:%SZ)

echo "== Uji alert: $N percobaan sudo gagal =="
echo "Mulai lokal : $START_LOCAL  ($(date +%Z))"
echo "Mulai UTC   : $START_UTC"
echo

i=0
while [ "$i" -lt "$N" ]; do
  i=$((i+1))
  # -S membaca kata sandi dari stdin, -k memaksa autentikasi ulang -> pam_unix mencatat
  # "authentication failure" di /var/log/auth.log tanpa perlu tty.
  echo "salah-$RANDOM-$i" | sudo -S -k true >/dev/null 2>&1 || true
  printf '  percobaan %d/%d selesai\n' "$i" "$N"
  sleep 1
done

echo
echo "Menunggu manager memproses (10 detik)..."
sleep 10

echo "--- baris terakhir /var/log/auth.log ---"
tail -n 5 /var/log/auth.log 2>/dev/null || echo "(auth.log tidak ada; sistem tanpa rsyslog?)"

echo
echo "--- alert baru di /var/ossec/logs/alerts/alerts.json ---"
python3 - "$START_LOCAL" <<'PY'
import json, re, sys

start = re.sub(r"\D", "", sys.argv[1])[:14]          # YYYYMMDDHHMMSS waktu lokal
rows = []
try:
    with open("/var/ossec/logs/alerts/alerts.json", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                a = json.loads(line)
            except Exception:
                continue
            if re.sub(r"\D", "", a.get("timestamp", ""))[:14] >= start:
                r = a.get("rule", {}) or {}
                ag = a.get("agent", {}) or {}
                rows.append((a.get("timestamp"), ag.get("id", "?"), r.get("id", "?"),
                             r.get("level", "?"), (r.get("description") or "")[:80],
                             (a.get("location") or "")))
except FileNotFoundError:
    print("alerts.json belum ada — manager mungkin belum menulis alert apa pun.")
    sys.exit(0)

if not rows:
    print("Tidak ada alert baru. Cek: sudo systemctl status wazuh-manager;")
    print("apakah <localfile><location>/var/log/auth.log</location> ada di /var/ossec/etc/ossec.conf?")
else:
    print(f"{len(rows)} alert baru:")
    for ts, aid, rid, lvl, desc, loc in rows[-10:]:
        print(f"  {ts}  agent={aid}  rule={rid}  level={lvl}  {desc}  [{loc}]")
    print("\nUntuk Bukti 3, salin: timestamp UTC, agent.id, rule id, dan deskripsi di atas,")
    print("lalu cari baris yang sama di dashboard: Threat Hunting > Events, filter agent.id.")
PY
echo
{ echo "uji mulai (lokal): $START_LOCAL  ($(date +%Z))"; echo "uji mulai (UTC)  : $START_UTC"; } \
  | tee /root/js-05-alert-test.txt
echo "Catatan jam uji disimpan di /root/js-05-alert-test.txt"
