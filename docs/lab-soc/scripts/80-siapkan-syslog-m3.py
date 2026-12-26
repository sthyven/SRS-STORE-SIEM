#!/usr/bin/env python3
"""80-siapkan-syslog-m3.py — siapkan penerima syslog M3 di soc-siem (Wazuh 4.x).

Dipakai untuk Checkpoint M3 / P-07 (dokumen: docs/lab-soc/P-07-panduan-m3-sumber-log.md).
Yang dikerjakan, semuanya idempoten dan bisa diulang:

  1. Menambah blok <remote> syslog UDP 514 di /var/ossec/etc/ossec.conf,
     DIBATASI hanya untuk alamat fw-core (allowed-ips, wajib ada di Wazuh),
     mendengarkan di IP manager 10.10.11.10.
  2. Menulis rule lokal 100200 supaya paket yang diblok OPNsense muncul sebagai
     alert (rule bawaan 87701 punya <options>no_log</options> -> tidak masuk
     alerts.json / dashboard).
  3. Memvalidasi konfigurasi dengan `wazuh-analysisd -t`; kalau gagal, cadangan
     ossec.conf dikembalikan otomatis.
  4. (opsional) --tz Asia/Jakarta  -> zona waktu host
     (opsional) --ntp 10.10.11.1  -> chrony memakai gateway lab sebagai sumber NTP
  5. Restart wazuh-manager lalu mencetak bukti untuk laporan.

Pakai (di soc-siem, sebagai root):
    sudo python3 80-siapkan-syslog-m3.py                 # rencana saja (dry-run)
    sudo python3 80-siapkan-syslog-m3.py --apply        # tulis + restart + bukti
    sudo python3 80-siapkan-syslog-m3.py --apply --tz Asia/Jakarta --ntp 10.10.11.1

Uji logika tanpa menyentuh sistem (dari Windows, memakai salinan ossec.conf):
    python 80-siapkan-syslog-m3.py --conf C:/path/ossec.conf --dry  # cetak hasil transformasi
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

DEFAULT_CONF = "/var/ossec/etc/ossec.conf"
DEFAULT_RULES = "/var/ossec/etc/rules"
RULE_NAME = "100200-opnsense-blok.xml"

RULE_XML = """<!-- 100200-opnsense-blok.xml — dibuat 80-siapkan-syslog-m3.py (M3 / P-07).
     Rule bawaan 87701 (pfSense firewall drop event) memakai <options>no_log</options>,
     jadi paket yang diblok OPNsense hanya masuk firewall log, bukan alerts.json.
     Rule anak ini menaikkan menjadi alert level 5 agar terlihat di dashboard. -->
<group name="local,pfsense,firewall,">
  <rule id="100200" level="5">
    <if_sid>87701</if_sid>
    <description>OPNsense: paket lintas zona diblok (filterlog).</description>
    <group>firewall_block,</group>
  </rule>
</group>
"""


def remote_block(manager_ip: str, allowed_ip: str) -> str:
    return (
        "  <remote>\n"
        "    <connection>syslog</connection>\n"
        "    <port>514</port>\n"
        "    <protocol>udp</protocol>\n"
        f"    <allowed-ips>{allowed_ip}</allowed-ips>\n"
        f"    <local_ip>{manager_ip}</local_ip>\n"
        "  </remote>\n"
    )


def add_syslog_remote(text: str, manager_ip: str, allowed_ip: str) -> tuple[str, bool]:
    """Sisipkan blok <remote> syslog setelah blok <remote> secure yang sudah ada."""
    if re.search(r"<connection>\s*syslog\s*</connection>", text):
        return text, False
    m = re.search(r"^[ \t]*</remote>[ \t]*\r?\n", text, flags=re.MULTILINE)
    if m:
        idx = m.end()
        return text[:idx] + remote_block(manager_ip, allowed_ip) + text[idx:], True
    # tidak ada <remote> sama sekali: sisipkan sebelum penutup </ossec_config> terakhir
    m = list(re.finditer(r"^[ \t]*</ossec_config>[ \t]*\r?\n", text, flags=re.MULTILINE))
    if not m:
        raise SystemExit("ossec.conf tidak mengenal </ossec_config> — berhenti, jangan tulis apa pun.")
    idx = m[-1].start()
    return text[:idx] + remote_block(manager_ip, allowed_ip) + text[idx:], True


def xml_ok(text: str) -> tuple[bool, str]:
    # ossec.conf kadang tidak punya satu akar tunggal (boleh beberapa <ossec_config>),
    # jadi bungkus dulu sebelum di-parse.
    try:
        ET.fromstring("<root>" + re.sub(r"<\?xml[^>]*\?>", "", text) + "</root>")
        return True, ""
    except ET.ParseError as e:
        return False, str(e)


def run(cmd: list[str], check: bool = False) -> subprocess.CompletedProcess:
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    except FileNotFoundError:
        cp = subprocess.CompletedProcess(cmd, 127, "", "perintah tidak ada: " + cmd[0])
    except subprocess.TimeoutExpired:
        cp = subprocess.CompletedProcess(cmd, 124, "", "waktu habis: " + " ".join(cmd))
    if check and cp.returncode != 0:
        raise SystemExit(f"GAGAL: {' '.join(cmd)} -> rc={cp.returncode}\n{cp.stdout}\n{cp.stderr}")
    return cp


def main() -> int:
    ap = argparse.ArgumentParser(description="Siapkan penerima syslog M3 (Wazuh) — aman diulang.")
    ap.add_argument("--conf", default=DEFAULT_CONF, help="ossec.conf (default %(default)s)")
    ap.add_argument("--rules-dir", default=DEFAULT_RULES, help="folder rule lokal (default %(default)s)")
    ap.add_argument("--manager-ip", default="10.10.11.10")
    ap.add_argument("--allowed-ip", default="10.10.11.1", help="IP sumber yang boleh mengirim syslog (fw-core LAN)")
    ap.add_argument("--tz", default=None, help="mis. Asia/Jakarta (hanya dengan --apply)")
    ap.add_argument("--ntp", default=None, help="mis. 10.10.11.1 (hanya dengan --apply)")
    ap.add_argument("--apply", action="store_true", help="tulis perubahan (tanpa ini: rencana saja)")
    ap.add_argument("--no-restart", action="store_true")
    ap.add_argument("--dry", action="store_true", help="cetak hasil transformasi ossec.conf lalu keluar")
    a = ap.parse_args()

    try:
        with open(a.conf, encoding="utf-8") as fh:
            original = fh.read()
    except FileNotFoundError:
        print(f"ossec.conf tidak ada: {a.conf}")
        return 2

    new_text, changed = add_syslog_remote(original, a.manager_ip, a.allowed_ip)
    ok, err = xml_ok(new_text)
    if not ok:
        print("HASIL TRANSFORMASI TIDAK VALID SEBAGAI XML:", err)
        return 2

    if a.dry:
        sys.stdout.buffer.write(new_text.encode("utf-8"))
        sys.stdout.buffer.flush()
        return 0

    print("== Rencana ==")
    print(f"  ossec.conf      : {a.conf}")
    print(f"  blok <remote>   : {'AKAN DITAMBAH' if changed else 'sudah ada (dilewati)'}")
    print(f"  allowed-ips     : {a.allowed_ip}  (hanya alamat ini yang diterima)")
    print(f"  local_ip / port : {a.manager_ip} / UDP 514")
    rule_path = os.path.join(a.rules_dir, RULE_NAME)
    print(f"  rule lokal 100200: {'akan ditulis' if not os.path.exists(rule_path) else 'sudah ada (dilewati)'} -> {rule_path}")
    if a.tz:
        print(f"  zona waktu      : {a.tz}")
    if a.ntp:
        print(f"  NTP (chrony)    : {a.ntp}")
    if not a.apply:
        print("\n(Dry-run — belum ada yang ditulis. Tambahkan --apply untuk menerapkan.)")
        return 0

    if getattr(os, "geteuid", lambda: 0)() != 0:
        print("PERINGATAN: bukan root; penulisan ke /var/ossec kemungkinan ditolak.")

    # --- 1. ossec.conf ---
    stamp = time.strftime("%Y%m%d-%H%M%S")
    if changed:
        backup = f"{a.conf}.bak-{stamp}"
        shutil.copy2(a.conf, backup)
        print(f"  cadangan ossec.conf: {backup}")
        with open(a.conf, "w", encoding="utf-8", newline="") as fh:
            fh.write(new_text)
    else:
        backup = None

    # --- 2. rule lokal ---
    rule_written = False
    if not os.path.exists(rule_path):
        with open(rule_path, "w", encoding="utf-8") as fh:
            fh.write(RULE_XML)
        rule_written = True
        print(f"  rule ditulis: {rule_path}")

    # --- 3. validasi konfigurasi ---
    analysisd = "/var/ossec/bin/wazuh-analysisd"
    if os.path.exists(analysisd):
        cp = run([analysisd, "-t"])
        if cp.returncode != 0:
            print("wazuh-analysisd -t GAGAL:")
            print((cp.stdout + cp.stderr).strip()[:1500])
            if backup:
                shutil.copy2(backup, a.conf)
                print(f"ossec.conf dikembalikan dari {backup}")
            if rule_written:
                os.remove(rule_path)
                print("rule baru dihapus lagi")
            return 1
        print("  wazuh-analysisd -t: OK")
    else:
        print("  (lewat) wazuh-analysisd tidak ditemukan — validasi XML saja sudah lulus")

    # --- 4. zona waktu / NTP (opsional) ---
    if a.tz:
        cp = run(["timedatectl", "set-timezone", a.tz])
        print("  timedatectl set-timezone:", "OK" if cp.returncode == 0 else (cp.stderr.strip() or "gagal"))
    if a.ntp:
        conf_d = "/etc/chrony/conf.d"
        try:
            os.makedirs(conf_d, exist_ok=True)
            with open(os.path.join(conf_d, "60-lab-ntp.conf"), "w", encoding="utf-8") as fh:
                fh.write(f"# dibuat 80-siapkan-syslog-m3.py — gateway lab sebagai sumber NTP\nserver {a.ntp} iburst prefer\n")
            cp = run(["systemctl", "restart", "chrony"])
            print("  chrony restart:", "OK" if cp.returncode == 0 else "gagal", f"(server {a.ntp})")
        except OSError as e:
            print("  chrony: gagal menulis konfigurasi:", e)

    # --- 5. restart + bukti ---
    if not a.no_restart:
        cp = run(["systemctl", "restart", "wazuh-manager"])
        if cp.returncode != 0:
            print("GAGAL restart wazuh-manager:", cp.stderr.strip()[:500])
            return 1
        time.sleep(6)

    print("\n== Bukti (salin ke laporan M3) ==")
    print("  is-active :", run(["systemctl", "is-active", "wazuh-manager"]).stdout.strip())
    ss = run(["ss", "-lunp"])
    ports = [l for l in ss.stdout.splitlines() if ":514 " in l]
    print("  port 514  :", ports[0].strip() if ports else "TIDAK ADA yang mendengarkan UDP 514")
    cfg = run(["grep", "-n", "-A6", "<connection>syslog</connection>", a.conf]).stdout.strip()
    print("  ossec.conf:\n" + "\n".join("    " + l for l in cfg.splitlines()[:8]) if cfg else "  ossec.conf: blok syslog tidak ditemukan?!")
    print("  uji net   : nc -vzu 10.10.11.10 514   (dari fw-core/Shell: logger -n 10.10.11.10 -P 514 -d 'uji m3')")
    print("  log mentah: tail -n 5 /var/ossec/logs/ossec.log | grep -i remote")
    print("\nSelesai. Jangan lupa atur di OPNsense: System > Settings > Logging > tab Remote,")
    print("tujuan 10.10.11.10 port 514 UDP, lalu Apply.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
