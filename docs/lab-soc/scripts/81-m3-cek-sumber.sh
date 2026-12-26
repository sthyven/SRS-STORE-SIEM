#!/usr/bin/env bash
# 81-m3-cek-sumber.sh — ringkasan bukti C-2/C-3 Milestone M3 (jalankan di soc-siem, root).
#
# Memeriksa: penerima syslog UDP 514, blok <remote> syslog, daftar agen,
# jumlah alert per agen/location dari alerts.json, dan rentang waktunya.
# Keluaran layar + /root/m3-cek-sumber.txt
#
# Pakai: sudo bash 81-m3-cek-sumber.sh
set -uo pipefail

OUT=/root/m3-cek-sumber.txt
ALERTS=/var/ossec/logs/alerts/alerts.json

{
  echo "=== M3 cek sumber log — $(date -Is) ==="
  echo "host : $(hostname)   ip: $(hostname -I 2>/dev/null)"
  echo
  echo "-- 1. penerima syslog (UDP 514) --"
  ss -lunp 2>/dev/null | grep ':514 ' || echo "TIDAK ADA UDP 514 — jalankan 80-siapkan-syslog-m3.py --apply"
  echo
  echo "-- 2. blok <remote> syslog di ossec.conf --"
  grep -A7 '<connection>syslog' /var/ossec/etc/ossec.conf 2>/dev/null || echo "(tidak ada blok syslog)"
  echo
  echo "-- 3. agen terdaftar --"
  /var/ossec/bin/agent_control -l 2>/dev/null || echo "(agent_control gagal — jalankan sebagai root)"
  echo
  echo "-- 4. alert per agen dan location --"
  ALERTS="$ALERTS" python3 - <<'PY'
import collections, json, os
path = os.environ.get("ALERTS", "/var/ossec/logs/alerts/alerts.json")
per = collections.Counter()
first = last = None
rules = collections.Counter()
bad = 0
try:
    with open(path, "r", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                bad += 1
                continue
            agent = (d.get("agent") or {})
            who = agent.get("name") or agent.get("id") or "?"
            per[(who, d.get("location", "?"))] += 1
            ts = d.get("timestamp")
            if ts:
                first = ts if first is None or ts < first else first
                last = ts if last is None or ts > last else last
            rid = (d.get("rule") or {}).get("id")
            if rid:
                rules[rid] += 1
except FileNotFoundError:
    print("(alerts.json belum ada)")
    raise SystemExit(0)
if not per:
    print("(belum ada alert)")
else:
    print(f"{'agent':<34} {'location':<16} {'jumlah':>7}")
    for (who, loc), n in per.most_common(30):
        print(f"{who:<34} {loc:<16} {n:>7}")
    print(f"\nrentang waktu : {first}  ..  {last}")
    print("rule terbanyak: " + ", ".join(f"{r}({n})" for r, n in rules.most_common(8)))
    if bad:
        print(f"baris tidak terbaca: {bad}")
PY
  echo
  echo "-- 5. kueri C-3 untuk dashboard (satu kueri, empat sumber) --"
  echo 'agent.name:("cli-lnx" or "srv-win" or "srv-web" or "'"$(hostname)"'") or location:"10.10.11.1"'
} | tee "$OUT"
