#!/usr/bin/env python3
"""85-pasang-retensi-m3.py — tetapkan kebijakan retensi 7 hari (ISM) di Wazuh indexer.

Bukti C-5 M3 (P-07). Jalankan di soc-siem sebagai root:
    sudo python3 85-pasang-retensi-m3.py            # tampilkan rencana
    sudo python3 85-pasang-retensi-m3.py --apply    # kirim policy + daftarkan indeks

Kebijakan: indeks `wazuh-alerts-4.x-*` pindah ke state `hapus` setelah 7 hari.
Kata sandi admin dibaca dari /root/wazuh-install-files (tidak ditulis ke berkas).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tarfile
from pathlib import Path

CA = "/etc/filebeat/certs/root-ca.pem"
BASE = "https://127.0.0.1:9200"
POLICY_ID = "retensi-7hari"
PATTERN = "wazuh-alerts-4.x-*"

POLICY = {
    "policy": {
        "description": "Retensi alert lab M3 - hapus setelah 7 hari",
        "default_state": "hot",
        "states": [
            {"name": "hot", "actions": [],
             "transitions": [{"state_name": "hapus",
                              "conditions": {"min_index_age": "7d"}}]},
            {"name": "hapus", "actions": [{"delete": {}}], "transitions": []},
        ],
        "ism_template": [{"index_patterns": [PATTERN], "priority": 100}],
    }
}


def admin_password() -> str:
    """Ambil kata sandi indexer `admin` dari berkas installer Wazuh."""
    direct = Path("/root/wazuh-install-files/wazuh-passwords.txt")
    text = ""
    if direct.is_file():
        text = direct.read_text(errors="replace")
    else:
        tb = Path("/root/wazuh-install-files.tar")
        if tb.is_file():
            with tarfile.open(tb) as tf:
                for name in tf.getnames():
                    if name.endswith("wazuh-passwords.txt"):
                        text = tf.extractfile(name).read().decode(errors="replace")
                        break
    want_next = False
    for line in text.splitlines():
        if "indexer_username: 'admin'" in line:
            want_next = True
            continue
        if want_next and "indexer_password:" in line:
            return line.split("'")[1]
    return ""


def curl(pw: str, *args: str, data: bytes | None = None) -> str:
    cmd = ["curl", "-s", "--cacert", CA, "-u", f"admin:{pw}", *args]
    if data is not None:
        cmd += ["-H", "Content-Type: application/json", "--data-binary", "@-"]
    out = subprocess.run(cmd, input=data, capture_output=True)
    return out.stdout.decode(errors="replace")


def main() -> int:
    ap = argparse.ArgumentParser(description="Tetapkan retensi 7 hari M3 (ISM)")
    ap.add_argument("--apply", action="store_true", help="kirim policy + daftarkan indeks")
    args = ap.parse_args()

    blob = json.dumps(POLICY, indent=2).encode()
    print("Policy yang akan dipasang:")
    print(blob.decode())
    print(f"\nindex_patterns : {PATTERN}\nstate hapus    : setelah 7 hari (min_index_age 7d)\n")

    if not args.apply:
        print("Dry-run. Tambahkan --apply untuk mengirim.")
        return 0

    pw = admin_password()
    if not pw:
        print("GAGAL: kata sandi admin indexer tidak ditemukan di /root/wazuh-install-files.",
              file=sys.stderr)
        return 1

    res = curl(pw, "-X", "PUT", f"{BASE}/_plugins/_ism/policies/{POLICY_ID}?pretty", data=blob)
    print("--- PUT policy ---")
    print(res[:2000])

    res = curl(pw, "-X", "POST", f"{BASE}/_plugins/_ism/add/{PATTERN}?pretty")
    print("--- POST add indeks ---")
    print(res[:1200])

    res = curl(pw, f"{BASE}/_plugins/_ism/explain/{PATTERN}?pretty")
    print("--- explain (ringkas) ---")
    print(res[:2000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
