import hmac
import ipaddress
import json
import os
import re
import shlex
import subprocess
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


TOKEN = os.environ.get("FIREWALL_API_TOKEN", "")
CIDRS = tuple(
    ipaddress.ip_network(value.strip(), strict=False)
    for value in os.environ.get("LAB_BLOCK_CIDRS", "172.29.0.0/24").split(",")
    if value.strip()
)
EXCLUDED = {
    value.strip()
    for value in os.environ.get(
        "LAB_EXCLUDED_IPS",
        "172.29.0.1,172.29.0.10,172.29.0.11,172.29.0.12,172.29.0.20,172.29.0.30",
    ).split(",")
    if value.strip()
}
AUTO_BLOCK_COMMENT = "srs-auto-block-until:"
MAX_AUTO_BLOCK_SECONDS = 60 * 60
EXPIRY_CHECK_INTERVAL_SECONDS = 5
FIREWALL_LOCK = threading.RLock()

if not TOKEN:
    raise RuntimeError("FIREWALL_API_TOKEN wajib diatur.")
if not CIDRS:
    raise RuntimeError("LAB_BLOCK_CIDRS harus memiliki sedikitnya satu CIDR.")


def allowed_address(value):
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return None
    if (
        not isinstance(address, ipaddress.IPv4Address)
        or address.is_loopback
        or address.is_multicast
        or address.is_unspecified
        or value in EXCLUDED
        or not any(address in network for network in CIDRS if network.version == address.version)
    ):
        return None
    return address


def run_iptables(*arguments):
    return subprocess.run(
        ["iptables", *arguments],
        capture_output=True,
        text=True,
        timeout=4,
        check=False,
    )


def input_rules():
    result = run_iptables("-S", "INPUT")
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Tidak dapat membaca aturan firewall.")
    rules = []
    for line in result.stdout.splitlines():
        try:
            parts = shlex.split(line)
        except ValueError:
            continue
        if len(parts) >= 6 and parts[:2] == ["-A", "INPUT"] and parts[-2:] == ["-j", "DROP"]:
            rules.append(parts)
    return rules


def rule_source(rule):
    try:
        source_index = rule.index("-s") + 1
        return ipaddress.ip_network(rule[source_index], strict=False)
    except (ValueError, IndexError):
        return None


def rule_expiry(rule):
    try:
        comment_index = rule.index("--comment") + 1
        comment = rule[comment_index]
    except (ValueError, IndexError):
        return None
    match = re.fullmatch(re.escape(AUTO_BLOCK_COMMENT) + r"(\d+)", comment)
    return int(match.group(1)) if match else None


def expire_timed_blocks(now=None):
    current_time = int(time.time()) if now is None else int(now)
    for rule in input_rules():
        expires_at = rule_expiry(rule)
        if expires_at is None or expires_at > current_time:
            continue
        result = run_iptables("-D", "INPUT", *rule[2:])
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "Aturan blokir kedaluwarsa gagal dihapus.")
        print(json.dumps({
            "event": "firewall_auto_block_expired",
            "source": str(rule_source(rule)),
            "expired_at": expires_at,
        }), flush=True)


def apply_block(value, expires_in=None):
    address = allowed_address(value)
    if address is None:
        raise ValueError("Alamat tidak termasuk allowlist jaringan lab.")
    if expires_in is not None and (
        isinstance(expires_in, bool)
        or not isinstance(expires_in, int)
        or not 1 <= expires_in <= MAX_AUTO_BLOCK_SECONDS
    ):
        raise ValueError("Durasi blokir otomatis harus antara 1 detik dan 60 menit.")

    with FIREWALL_LOCK:
        expire_timed_blocks()
        network = ipaddress.ip_network(f"{address}/32")
        for rule in input_rules():
            source = rule_source(rule)
            if source is not None and address in source:
                expires_at = rule_expiry(rule)
                return {
                    "ip_address": str(address),
                    "status": "already_blocked",
                    "expires_at": (
                        datetime.fromtimestamp(expires_at, timezone.utc).isoformat()
                        if expires_at is not None else None
                    ),
                }

        arguments = ["-I", "INPUT", "1", "-s", str(network)]
        expires_at = None
        if expires_in is not None:
            expires_at = int(time.time()) + expires_in
            arguments.extend([
                "-m", "comment", "--comment", f"{AUTO_BLOCK_COMMENT}{expires_at}",
            ])
        arguments.extend(["-j", "DROP"])
        result = run_iptables(*arguments)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "Aturan firewall gagal diterapkan.")
        return {
            "ip_address": str(address),
            "status": "blocked",
            "expires_at": (
                datetime.fromtimestamp(expires_at, timezone.utc).isoformat()
                if expires_at is not None else None
            ),
        }


def blocked_addresses():
    with FIREWALL_LOCK:
        expire_timed_blocks()
        addresses = {}
        for rule in input_rules():
            source = rule_source(rule)
            if source is None:
                continue
            network_address = str(source.network_address)
            expires_at = rule_expiry(rule)
            addresses[network_address] = {
                "ip_address": network_address,
                "expires_at": (
                    datetime.fromtimestamp(expires_at, timezone.utc).isoformat()
                    if expires_at is not None else None
                ),
            }
        return [addresses[address] for address in sorted(addresses)]


def expiry_worker():
    while True:
        try:
            with FIREWALL_LOCK:
                expire_timed_blocks()
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            print(json.dumps({
                "event": "firewall_auto_block_expiry_failed",
                "reason": str(exc),
            }), flush=True)
        time.sleep(EXPIRY_CHECK_INTERVAL_SECONDS)


class FirewallHandler(BaseHTTPRequestHandler):
    server_version = "SRS-Lab-Firewall"

    def log_message(self, format_string, *args):
        print(json.dumps({"event": "firewall_api", "message": format_string % args}), flush=True)

    def send_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def is_authorized(self):
        supplied = self.headers.get("Authorization", "")
        expected = f"Bearer {TOKEN}"
        return hmac.compare_digest(supplied, expected)

    def do_GET(self):
        if self.path == "/health":
            self.send_json(200, {"status": "ok"})
            return
        if self.path != "/api/blocks":
            self.send_json(404, {"detail": "Rute tidak ditemukan."})
            return
        if not self.is_authorized():
            self.send_json(401, {"detail": "Autentikasi firewall diperlukan."})
            return
        try:
            self.send_json(200, {"items": blocked_addresses()})
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            self.send_json(503, {"detail": str(exc)})

    def do_POST(self):
        if self.path != "/api/blocks":
            self.send_json(404, {"detail": "Rute tidak ditemukan."})
            return
        if not self.is_authorized():
            self.send_json(401, {"detail": "Autentikasi firewall diperlukan."})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json(400, {"detail": "Content-Length tidak valid."})
            return
        if size < 1 or size > 4096:
            self.send_json(400, {"detail": "Ukuran request tidak valid."})
            return
        try:
            payload = json.loads(self.rfile.read(size))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.send_json(400, {"detail": "JSON tidak valid."})
            return
        if not isinstance(payload, dict) or not isinstance(payload.get("ip_address"), str):
            self.send_json(400, {"detail": "ip_address wajib berupa alamat IP."})
            return
        try:
            result = apply_block(
                payload["ip_address"].strip(),
                expires_in=payload.get("expires_in"),
            )
        except ValueError as exc:
            self.send_json(400, {"detail": str(exc)})
            return
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            self.send_json(503, {"detail": str(exc)})
            return
        self.send_json(200 if result["status"] == "already_blocked" else 201, result)


if __name__ == "__main__":
    threading.Thread(target=expiry_worker, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8088), FirewallHandler).serve_forever()
