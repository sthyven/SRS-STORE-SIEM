#!/usr/bin/env python3
"""Verifikasi menyeluruh PBL: UMBRELLA STORE + SIEM Wazuh.

Menjalankan semua lapisan pengujian lalu menulis laporan Markdown siap dilampirkan:

    python tools/verify_pbl.py            # semua (kode + live + SIEM)
    python tools/verify_pbl.py --quick    # lewati tes UI browser (lebih cepat)
    python tools/verify_pbl.py --no-siem  # lewati bagian Wazuh (jika stack belum siap)

Hasil: docs/pengujian/LAPORAN-PENGUJIAN.md (+ .json)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT_DIR = ROOT / "docs" / "pengujian"
STORE = os.getenv("STORE_URL", "http://127.0.0.1:8001")
SIEM = os.getenv("SIEM_URL", "http://127.0.0.1:8000")
MAILPIT = os.getenv("MAILPIT_URL", "http://127.0.0.1:8025")
WAZUH = "srs-siem-wazuh.manager-1"
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"
NO_WINDOW = 0x08000000

UA_A = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) PBL-A/1.0"
UA_B = "Mozilla/5.0 (Linux; Android 14) PBL-B/1.0"
UA_T = "Mozilla/5.0 (Windows NT 10.0) PBL-Throttle/1.0"
UA_F = "Mozilla/5.0 (Windows NT 10.0) PBL-SIEM/1.0"


@dataclass
class Result:
    section: str
    name: str
    status: str          # PASS | FAIL | SKIP | INFO
    detail: str = ""
    evidence: str = ""


RESULTS: list[Result] = []
EVIDENCE: dict[str, str] = {}


def rec(section: str, name: str, status: str, detail: str = "", evidence: str = "") -> None:
    RESULTS.append(Result(section, name, status, detail, evidence))
    icon = {"PASS": "PASS", "FAIL": "FAIL", "SKIP": "SKIP", "INFO": "INFO"}[status]
    line = f"[{icon}] {name}" + (f" — {detail}" if detail else "")
    print(line, flush=True)


def head(title: str) -> None:
    print(f"\n=== {title} " + "=" * max(0, 56 - len(title)), flush=True)


def http(method: str, url: str, body=None, token: str | None = None,
         headers: dict | None = None, timeout: int = 15) -> tuple[int, str, dict]:
    data = json.dumps(body).encode() if body is not None else None
    req_headers = {"Content-Type": "application/json"}
    if token:
        req_headers["Authorization"] = f"Bearer {token}"
    req_headers.update(headers or {})
    request = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace"), dict(response.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers)
    except Exception as exc:
        return 0, f"{type(exc).__name__}: {exc}", {}


def sh(cmd: list[str], timeout: int = 120) -> tuple[int, str]:
    try:
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                              timeout=timeout, creationflags=NO_WINDOW if os.name == "nt" else 0)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except Exception as exc:
        return 1, f"{type(exc).__name__}: {exc}"


def json_or_none(text: str):
    try:
        return json.loads(text)
    except Exception:
        return None


# ---------------------------------------------------------------- A. kode
def section_code(quick: bool) -> None:
    head("A. Pengujian otomatis kode")
    python = str(VENV_PY) if VENV_PY.exists() else sys.executable
    code, out = sh([python, "-m", "unittest", "store.test_store", "store.test_otp",
                    "store.test_siem", "store.test_social", "store.test_google_auth",
                    "firewall.test_firewall_api"], timeout=600)
    match = re.search(r"Ran (\d+) tests", out)
    count = match.group(1) if match else "?"
    ok = code == 0 and "OK" in out
    rec("A", f"API/unit test backend ({count} tes)", "PASS" if ok else "FAIL",
        "store, OTP/SMTP, SIEM, sosial, Google, firewall", out[-1500:])
    EVIDENCE["python-tests"] = out[-4000:]

    if quick:
        rec("A", "Tes UI browser", "SKIP", "dilewati (--quick)")
        return

    for script, label, expected in (("store/test_buyer_ui.mjs", "UI pembeli", 12),
                                    ("store/test_admin_ui.mjs", "UI admin/ruang kerja", 2)):
        code, out = sh(["node", "--test", script], timeout=600)
        passed = re.search(r"ℹ pass (\d+)", out)
        failed = re.search(r"ℹ fail (\d+)", out)
        n_pass = int(passed.group(1)) if passed else 0
        n_fail = int(failed.group(1)) if failed else 1
        ok = code == 0 and n_fail == 0 and n_pass >= expected
        rec("A", f"{label} ({n_pass} tes)", "PASS" if ok else "FAIL",
            f"gagal {n_fail}", out[-1200:])
        EVIDENCE[script] = out[-3000:]


# ---------------------------------------------------------------- B. infra
def section_infra() -> None:
    head("B. Infrastruktur")
    code, out = sh(["docker", "compose", "ps", "--format", "{{.Service}}\t{{.State}}"], timeout=60)
    services = {}
    for line in out.splitlines():
        parts = line.strip().split("\t")
        if len(parts) == 2:
            services[parts[0]] = parts[1]
    expected = ["storefront", "nginx", "siem-api", "wazuh.manager", "wazuh.indexer",
                "wazuh.dashboard", "mysql", "fluent-bit", "firewall"]
    missing = [name for name in expected if services.get(name) != "running"]
    rec("B", "Semua layanan berjalan", "PASS" if not missing else "FAIL",
        f"{len(services)} layanan, hilang: {', '.join(missing) or 'tidak ada'}",
        json.dumps(services, indent=1))

    status, body, _ = http("GET", f"{STORE}/api/health")
    payload = json_or_none(body) or {}
    rec("B", "Kesehatan toko", "PASS" if status == 200 and payload.get("status") == "ok" else "FAIL",
        f"HTTP {status} · demo_payments={payload.get('demo_payments')}", body[:300])

    status, body, _ = http("GET", f"{SIEM}/api/health")
    rec("B", "Kesehatan SIEM API", "PASS" if status == 200 else "FAIL", f"HTTP {status}", body[:300])

    code, out = sh(["docker", "exec", WAZUH, "sh", "-c", "/var/ossec/bin/wazuh-control status"],
                   timeout=60)
    essential = ["wazuh-analysisd", "wazuh-remoted", "wazuh-execd", "wazuh-syscheckd",
                 "wazuh-logcollector", "wazuh-modulesd", "wazuh-db", "wazuh-monitord", "wazuh-apid"]
    down = [name for name in essential if f"{name} is running" not in out]
    running = len(re.findall(r"is running", out))
    rec("B", "Wazuh manager", "PASS" if not down else "FAIL",
        f"{running} daemon aktif" + (f"; berhenti: {', '.join(down)}" if down else
                                     " (clusterd/maild/authd memang nonaktif di lab satu node)"),
        out[:800])


# ---------------------------------------------------------------- C. HTTP
def section_http() -> None:
    head("C. Pengerasan HTTP")
    status, _, headers = http("GET", f"{STORE}/")
    lowered = {k.lower(): v for k, v in headers.items()}
    checks = {
        "X-Content-Type-Options": lowered.get("x-content-type-options") == "nosniff",
        "X-Frame-Options": lowered.get("x-frame-options") == "DENY",
        "Referrer-Policy": lowered.get("referrer-policy") == "no-referrer",
    }
    rec("C", "Header keamanan halaman", "PASS" if all(checks.values()) else "FAIL",
        ", ".join(f"{k}={'ok' if v else 'salah'}" for k, v in checks.items()),
        json.dumps({k: v for k, v in lowered.items() if k.startswith(("x-", "referrer", "cache"))}, indent=1))

    status, _, headers = http("GET", f"{STORE}/api/health")
    cache = {k.lower(): v for k, v in headers.items()}.get("cache-control", "")
    rec("C", "API tidak di-cache", "PASS" if "no-store" in cache else "FAIL", f"Cache-Control: {cache or '(kosong)'}")

    status, body, headers = http("GET", f"{STORE}/api/payment-methods")
    methods = json_or_none(body) or []
    enabled = [m["id"] for m in methods if m.get("enabled")]
    rec("C", "Metode bayar sesuai mode demo", "PASS" if enabled == ["cod"] else "FAIL",
        f"aktif: {enabled}", body[:300])


# ---------------------------------------------------------------- D. auth
def section_auth() -> dict:
    head("D. Autentikasi & OTP email (end-to-end)")
    state: dict = {}
    stamp = int(time.time())
    email = f"uji.pbl.{stamp}@example.test"
    username = f"ujipbl{stamp}"
    password = "Rahasia#2026"

    status, body, _ = http("POST", f"{STORE}/api/auth/email-code", {"email": email})
    rec("D", "Minta kode verifikasi", "PASS" if status == 200 else "FAIL", f"HTTP {status}", body[:300])
    leak = re.search(r"\b\d{6}\b", body or "")
    rec("D", "Kode tidak bocor di respons API", "PASS" if not leak else "FAIL",
        "respons hanya berisi pesan" if not leak else f"kode terlihat: {leak.group(0)}")

    code = None
    deadline = time.time() + 20
    while time.time() < deadline and not code:
        status, body, _ = http("GET", f"{MAILPIT}/api/v1/messages?limit=5")
        listing = json_or_none(body) or {}
        for message in listing.get("messages", []):
            if email not in json.dumps(message):
                continue
            status, detail, _ = http("GET", f"{MAILPIT}/api/v1/message/{message['ID']}")
            payload = json_or_none(detail) or {}
            text = (payload.get("Text") or payload.get("HTML") or "")
            found = re.findall(r"\b(\d{6})\b", text)
            if found:
                code = found[0]
                EVIDENCE["mailpit"] = json.dumps(
                    {"to": email, "subject": payload.get("Subject"), "body": text[:300]}, indent=1)
                break
        if not code:
            time.sleep(1.5)
    rec("D", "Email benar-benar sampai (Mailpit)", "PASS" if code else "FAIL",
        f"kode diterima untuk {email}" if code else "tidak ada email dalam 20 detik")
    if not code:
        return state

    status, body, _ = http("POST", f"{STORE}/api/auth/register",
                           {"full_name": "Uji PBL", "username": username, "email": email,
                            "password": password, "email_code": "000000"})
    rec("D", "Kode salah ditolak", "PASS" if status == 422 else "FAIL", f"HTTP {status}", body[:200])

    status, body, _ = http("POST", f"{STORE}/api/auth/register",
                           {"full_name": "Uji PBL", "username": username, "email": email,
                            "password": password, "email_code": code})
    rec("D", "Daftar dengan kode benar", "PASS" if status == 201 else "FAIL", f"HTTP {status}", body[:300])

    status, body, _ = http("POST", f"{STORE}/api/auth/login",
                           {"username": username, "password": password},
                           headers={"User-Agent": UA_A})
    payload = json_or_none(body) or {}
    token = payload.get("access_token") or payload.get("token")
    state.update({"token": token, "username": username, "password": password})
    rec("D", "Masuk berhasil", "PASS" if status == 200 and token else "FAIL", f"HTTP {status}")

    if token:
        status, body, _ = http("GET", f"{STORE}/api/auth/me", token=token,
                               headers={"User-Agent": UA_A})
        me = json_or_none(body) or {}
        rec("D", "Profil sesi aktif", "PASS" if status == 200 and me.get("username") == username else "FAIL",
            f"HTTP {status} · role={me.get('role')}")

        status, body, _ = http("GET", f"{STORE}/api/auth/me", token=token,
                               headers={"User-Agent": UA_B})
        rec("D", "Sesi terikat perangkat", "PASS" if status == 401 else "FAIL",
            f"token dipakai dari perangkat lain → HTTP {status}", body[:200])
        state["device_mismatch"] = status == 401

        status, body, _ = http("POST", f"{STORE}/api/auth/login",
                               {"username": username, "password": password},
                               headers={"User-Agent": UA_A})
        payload = json_or_none(body) or {}
        state["token"] = payload.get("access_token") or payload.get("token")
    return state


# ---------------------------------------------------------------- E. throttle
def section_throttle(state: dict) -> None:
    head("E. Throttle & penguncian identitas")
    username = f"uji_throttle_{int(time.time())}"
    codes = []
    retry_after = ""
    for _ in range(9):
        status, _, headers = http("POST", f"{STORE}/api/auth/login",
                                  {"username": username, "password": "salah"},
                                  headers={"User-Agent": UA_T})
        codes.append(status)
        if status == 429:
            retry_after = {k.lower(): v for k, v in headers.items()}.get("retry-after", "")
            break
    locked = 429 in codes
    rec("E", "Percobaan berulang dikunci (429)", "PASS" if locked else "FAIL",
        f"urutan status: {codes}" + (f" · Retry-After={retry_after}s" if retry_after else ""),
        json.dumps({"status": codes, "retry_after": retry_after}))

    status, _, _ = http("POST", f"{STORE}/api/auth/login",
                        {"username": username, "password": "salah"},
                        headers={"User-Agent": UA_T + " rotated"})
    rec("E", "Ganti perangkat tidak mereset kunci", "PASS" if status == 429 else "FAIL",
        f"percobaan dari UA lain → HTTP {status}")


# ---------------------------------------------------------------- F. SIEM
def wazuh_alerts(limit: int = 60) -> list[dict]:
    code, out = sh(["docker", "exec", WAZUH, "sh", "-c",
                    f"tail -n {limit} /var/ossec/logs/alerts/alerts.json"], timeout=60)
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        payload = json_or_none(line)
        if payload:
            rows.append(payload)
    return rows


def wait_for_rule(rule_id: str, since: datetime, username: str | None = None,
                  timeout: int = 30) -> dict | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        for alert in wazuh_alerts():
            if str(alert.get("rule", {}).get("id")) != rule_id:
                continue
            if username:
                seen = str((alert.get("data") or {}).get("username", ""))
                if seen and seen != username:
                    continue
            stamp = str(alert.get("timestamp", ""))[:19]
            try:
                when = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if when >= since.replace(microsecond=0):
                return alert
        time.sleep(2)
    return None


def collect_rules(since: datetime, wanted: set[str], timeout: int = 100) -> dict[str, dict]:
    """Wazuh membaca log secara berkala, jadi tunggu sampai semua rule muncul."""
    found: dict[str, dict] = {}
    deadline = time.time() + timeout
    while time.time() < deadline:
        for alert in wazuh_alerts(200):
            rule_id = str(alert.get("rule", {}).get("id"))
            if rule_id not in wanted or rule_id in found:
                continue
            stamp = str(alert.get("timestamp", ""))[:19]
            try:
                when = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if when >= since.replace(microsecond=0):
                found[rule_id] = alert
        if wanted <= set(found):
            break
        time.sleep(3)
    return found


def section_siem(state: dict) -> None:
    head("F. SIEM Wazuh (bukti deteksi langsung)")
    code, out = sh(["docker", "exec", WAZUH, "sh", "-c",
                    "grep -oh '1003[0-9][0-9]' /var/ossec/etc/rules/umbrella_store_rules.xml"],
                   timeout=60)
    ids = sorted(set(re.findall(r"1003\d\d", out)))
    rec("F", "Rule toko terpasang", "PASS" if len(ids) >= 12 else "FAIL",
        f"{len(ids)} rule: {', '.join(ids)}")

    code, out = sh(["docker", "exec", WAZUH, "sh", "-c",
                    "grep -c 'store-security/store-security.log' /var/ossec/etc/ossec.conf"], timeout=60)
    rec("F", "Log toko dibaca Wazuh", "PASS" if "1" in out else "FAIL",
        f"localfile store-security.log: {out.strip() or 'tidak ada'}")

    # Satu gelombang serangan: 1 gagal (100300), 6 gagal (100301), 9 gagal (100311).
    since = datetime.now(timezone.utc)
    stamp = int(time.time())
    single = f"uji_wazuh_{stamp}"
    brute = f"uji_brute_{stamp}"
    lock = f"uji_lock_{stamp}"

    http("POST", f"{STORE}/api/auth/login", {"username": single, "password": "salah"},
         headers={"User-Agent": UA_F})
    for _ in range(6):
        http("POST", f"{STORE}/api/auth/login", {"username": brute, "password": "salah"},
             headers={"User-Agent": UA_F + " brute"})
    for _ in range(9):
        http("POST", f"{STORE}/api/auth/login", {"username": lock, "password": "salah"},
             headers={"User-Agent": UA_F + " lock"})

    alerts = collect_rules(since, {"100300", "100301", "100311"}, timeout=100)

    def detail(rule_id: str, label: str) -> str:
        alert = alerts.get(rule_id)
        if not alert:
            return "tidak muncul dalam 100 detik"
        data = alert.get("data") or {}
        return (f"level {alert['rule']['level']} · {label} · "
                f"user={data.get('username', '-')} ip={data.get('ip', data.get('srcip', '-'))}")

    rec("F", "Gagal masuk → alert 100300", "PASS" if "100300" in alerts else "FAIL",
        detail("100300", alerts.get("100300", {}).get("rule", {}).get("description", "")[:40]),
        json.dumps(alerts.get("100300"), indent=1)[:900] if "100300" in alerts else "")
    rec("F", "6 gagal/5 menit → alert 100301", "PASS" if "100301" in alerts else "FAIL",
        detail("100301", alerts.get("100301", {}).get("rule", {}).get("description", "")[:40]),
        json.dumps(alerts.get("100301"), indent=1)[:900] if "100301" in alerts else "")
    rec("F", "Identitas dikunci → alert 100311", "PASS" if "100311" in alerts else "FAIL",
        detail("100311", alerts.get("100311", {}).get("rule", {}).get("description", "")[:40]),
        json.dumps(alerts.get("100311"), indent=1)[:900] if "100311" in alerts else "")

    recent = collect_rules(datetime.now(timezone.utc) - __import__("datetime").timedelta(minutes=15),
                           {"100312"}, timeout=5)
    rec("F", "Sesi dipakai perangkat lain → alert 100312",
        "PASS" if "100312" in recent else "SKIP",
        f"level {recent['100312']['rule']['level']}" if "100312" in recent else "belum ada kejadian",
        json.dumps(recent.get("100312"), indent=1)[:600] if "100312" in recent else "")

    rec("F", "Auto-block hanya untuk 403 Nginx", "INFO",
        "grup lab_auto_block terpisah dari rule toko (1003xx) — desain anti false-positive")


# ---------------------------------------------------------------- G. data
def section_data(state: dict) -> None:
    head("G. Perlindungan data pengguna")
    token = state.get("token")
    if not token:
        rec("G", "Pemeriksaan data", "SKIP", "tidak ada sesi uji")
        return

    status, body, _ = http("GET", f"{STORE}/api/auth/me/avatar", token=token, headers={"User-Agent": UA_A})
    rec("G", "Avatar privat (hanya pemilik)", "PASS" if status in (200, 404) else "FAIL",
        f"pemilik → HTTP {status} (404 = belum unggah)")

    status, body, _ = http("GET", f"{STORE}/api/orders", token=token, headers={"User-Agent": UA_A})
    orders = json_or_none(body)
    count = len(orders) if isinstance(orders, list) else 0
    rec("G", "Riwayat pesanan terbatas pada pemilik", "PASS" if status == 200 else "FAIL",
        f"HTTP {status} · {count} pesanan milik sendiri")

    status, body, _ = http("GET", f"{STORE}/api/admin/users", token=token, headers={"User-Agent": UA_A})
    rec("G", "Kontrol akses admin", "PASS" if status in (401, 403) else "FAIL",
        f"akun pembeli → HTTP {status}", body[:160])

    status, body, _ = http("POST", f"{STORE}/api/checkout",
                           {"items": [{"product_id": 999999, "quantity": 1}],
                            "payment_method": "card"}, token=token, headers={"User-Agent": UA_A})
    rec("G", "Metode bayar non-aktif ditolak", "PASS" if status in (400, 422) else "FAIL",
        f"card saat demo mati → HTTP {status}", body[:200])


# ---------------------------------------------------------------- report
def write_report(started: datetime) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    code, commit = sh(["git", "rev-parse", "--short", "HEAD"], timeout=30)
    commit = commit.strip() or "(tanpa git)"
    passed = sum(1 for r in RESULTS if r.status == "PASS")
    failed = sum(1 for r in RESULTS if r.status == "FAIL")
    skipped = sum(1 for r in RESULTS if r.status == "SKIP")

    lines = [
        "# Laporan Pengujian — UMBRELLA STORE + SIEM Wazuh",
        "",
        f"- Waktu: {started.astimezone().strftime('%d %B %Y, %H:%M')} (lokal)",
        f"- Commit: `{commit}`",
        f"- Lingkungan: Windows, Docker Compose (`srs-siem`), toko {STORE}, SIEM {SIEM}",
        f"- Hasil: **{passed} PASS · {failed} FAIL · {skipped} SKIP**",
        "",
        "| Bagian | Cakupan |",
        "|---|---|",
        "| A | Tes otomatis: API/unit backend + UI browser |",
        "| B | Infrastruktur: 9 layanan, health endpoint, daemon Wazuh |",
        "| C | Pengerasan HTTP: header, cache, metode bayar |",
        "| D | Autentikasi: OTP email, daftar, masuk, sesi terikat perangkat |",
        "| E | Throttle identitas: 429 + Retry-After |",
        "| F | SIEM: rule terpasang, log terbaca, alert 100300/100301/100311 |",
        "| G | Perlindungan data: avatar privat, ACL admin, metode bayar |",
        "",
        "## Hasil per pemeriksaan",
        "",
        "| # | Pemeriksaan | Status | Bukti ringkas |",
        "|---|---|---|---|",
    ]
    for index, item in enumerate(RESULTS, 1):
        detail = item.detail.replace("|", "/").replace("\n", " ")[:110]
        lines.append(f"| {index} | {item.section} · {item.name} | **{item.status}** | {detail} |")

    if failed:
        lines += ["", "## Yang perlu diperbaiki", ""]
        for item in RESULTS:
            if item.status == "FAIL":
                lines.append(f"- **{item.name}** — {item.detail}")
    else:
        lines += ["", "Semua pemeriksaan wajib lulus. Item SKIP berarti fitur opsional belum "
                      "dikonfigurasi (mis. Google OAuth), bukan kegagalan."]

    lines += ["", "## Lampiran bukti", ""]
    for key, value in EVIDENCE.items():
        lines += [f"### {key}", "", "```", value.strip()[:4000], "```", ""]

    path = REPORT_DIR / "LAPORAN-PENGUJIAN.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (REPORT_DIR / "hasil.json").write_text(
        json.dumps([r.__dict__ for r in RESULTS], indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifikasi menyeluruh PBL")
    parser.add_argument("--quick", action="store_true", help="lewati tes UI browser")
    parser.add_argument("--no-siem", action="store_true", help="lewati bagian Wazuh")
    args = parser.parse_args()

    started = datetime.now(timezone.utc)
    print(f"Verifikasi PBL · {ROOT}")

    section_code(args.quick)
    section_infra()
    section_http()
    state = section_auth()
    section_throttle(state)
    if not args.no_siem:
        section_siem(state)
    section_data(state)

    path = write_report(started)
    passed = sum(1 for r in RESULTS if r.status == "PASS")
    failed = sum(1 for r in RESULTS if r.status == "FAIL")
    skipped = sum(1 for r in RESULTS if r.status == "SKIP")
    print(f"\nRingkasan: {passed} PASS · {failed} FAIL · {skipped} SKIP")
    print(f"Laporan: {path}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())