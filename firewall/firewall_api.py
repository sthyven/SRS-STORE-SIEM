import hmac
import ipaddress
import json
import os
import shlex
import subprocess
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


def blocked_addresses():
    result = run_iptables("-S", "INPUT")
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Tidak dapat membaca aturan firewall.")
    addresses = set()
    for line in result.stdout.splitlines():
        parts = shlex.split(line)
        if len(parts) >= 6 and parts[:2] == ["-A", "INPUT"] and parts[-2:] == ["-j", "DROP"]:
            source_index = parts.index("-s") + 1 if "-s" in parts else -1
            if source_index > 0:
                try:
                    addresses.add(str(ipaddress.ip_network(parts[source_index], strict=False).network_address))
                except ValueError:
                    continue
    return [{"ip_address": address} for address in sorted(addresses)]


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
        address = allowed_address(payload["ip_address"].strip())
        if address is None:
            self.send_json(400, {"detail": "Alamat tidak termasuk allowlist jaringan lab."})
            return
        source = f"{address}/32"
        check = run_iptables("-C", "INPUT", "-s", source, "-j", "DROP")
        if check.returncode == 0:
            self.send_json(200, {"ip_address": str(address), "status": "already_blocked"})
            return
        if check.returncode != 1:
            self.send_json(503, {"detail": check.stderr.strip() or "Pemeriksaan aturan firewall gagal."})
            return
        result = run_iptables("-I", "INPUT", "1", "-s", source, "-j", "DROP")
        if result.returncode:
            self.send_json(503, {"detail": result.stderr.strip() or "Aturan firewall gagal diterapkan."})
            return
        self.send_json(201, {"ip_address": str(address), "status": "blocked"})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8088), FirewallHandler).serve_forever()
