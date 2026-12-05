"""SRS Store SIEM console: JWT-authenticated API and Wazuh alert reader."""

import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import secrets
import sqlite3
import urllib.error
import urllib.request
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel, Field, field_validator


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("APP_DATA_DIR", str(BASE_DIR))).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = Path(os.getenv("DB_PATH", str(DATA_DIR / "app.db"))).resolve()
LOG_PATH = Path(os.getenv("SECURITY_LOG_PATH", str(DATA_DIR / "security.log"))).resolve()
ALERTS_PATH = Path(os.getenv("WAZUH_ALERTS_FILE", str(DATA_DIR / "wazuh-alerts.json"))).resolve()
ACCESS_TOKEN_MINUTES = 15
REFRESH_TOKEN_DAYS = 7
MIN_AUTO_BLOCK_LEVEL = int(os.getenv("AUTO_BLOCK_MIN_LEVEL", "10"))
AUTO_BLOCK_ENABLED = os.getenv("AUTO_BLOCK_ENABLED", "false").lower() == "true"
AUTO_BLOCK_DURATION_SECONDS = 60 * 60
TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
FIREWALL_API_URL = os.getenv("FIREWALL_API_URL", "").rstrip("/")
FIREWALL_API_TOKEN = os.getenv("FIREWALL_API_TOKEN", "")
JWT_SECRET = os.getenv("JWT_SECRET", "")
if JWT_SECRET and len(JWT_SECRET) < 32:
    raise RuntimeError("JWT_SECRET harus memiliki sedikitnya 32 karakter.")
if not JWT_SECRET:
    JWT_SECRET = secrets.token_urlsafe(48)

pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")
security_logger = logging.getLogger("srs.security")
security_logger.setLevel(logging.INFO)
security_logger.propagate = False
if not security_logger.handlers:
    handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s"))
    security_logger.addHandler(handler)

if not os.getenv("JWT_SECRET"):
    security_logger.warning(json.dumps({
        "event": "configuration_warning",
        "message": "JWT_SECRET tidak diatur; token lokal tidak bertahan setelah restart.",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }))


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=30, pattern=r"^[a-zA-Z0-9_]+$")
    email: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        local, separator, domain = normalized.partition("@")
        if not separator or not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
            raise ValueError("Email tidak valid.")
        return normalized


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=128)


class BlockRequest(BaseModel):
    ip_address: str


@contextmanager
def get_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'analyst',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS processed_alerts (
                event_id TEXT PRIMARY KEY,
                processed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                response TEXT NOT NULL DEFAULT 'observed'
            )
        """)
        admin_username = os.getenv("INITIAL_ADMIN_USERNAME", "").strip()
        admin_password = os.getenv("INITIAL_ADMIN_PASSWORD", "")
        if admin_username and admin_password:
            if len(admin_password) < 12:
                raise RuntimeError("INITIAL_ADMIN_PASSWORD harus memiliki sedikitnya 12 karakter.")
            existing = conn.execute(
                "SELECT id, role FROM users WHERE username = ?", (admin_username,)
            ).fetchone()
            if existing is None:
                conn.execute(
                    "INSERT INTO users (username, email, password_hash, role) VALUES (?, ?, ?, 'admin')",
                    (admin_username, f"{admin_username}@local.invalid", pwd_context.hash(admin_password)),
                )
            elif existing["role"] != "admin":
                conn.execute("UPDATE users SET role = 'admin' WHERE id = ?", (existing["id"],))


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def log_security_event(event: str, **fields: Any) -> None:
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": event,
        **fields,
    }
    security_logger.info(json.dumps(record, ensure_ascii=True, separators=(",", ":")))


def create_token(user: sqlite3.Row, token_type: str, expires: timedelta) -> str:
    now = datetime.now(timezone.utc)
    claims = {
        "sub": str(user["id"]),
        "username": user["username"],
        "type": token_type,
        "iat": now,
        "exp": now + expires,
    }
    return jwt.encode(claims, JWT_SECRET, algorithm="HS256")


def decode_token(token: str, expected_type: str = "access") -> dict[str, Any]:
    try:
        claims = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
    except JWTError as exc:
        raise HTTPException(status_code=401, detail="Token tidak valid atau kedaluwarsa.") from exc
    if claims.get("type") != expected_type:
        raise HTTPException(status_code=401, detail="Jenis token tidak sesuai.")
    return claims


def get_current_user(request: Request) -> dict[str, Any]:
    authorization = request.headers.get("Authorization", "")
    scheme, separator, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not separator or not token.strip():
        raise HTTPException(status_code=401, detail="Autentikasi diperlukan.")
    claims = decode_token(token.strip())
    with get_db() as conn:
        user = conn.execute(
            "SELECT id, username, email, role FROM users WHERE id = ?",
            (claims.get("sub"),),
        ).fetchone()
    if user is None:
        raise HTTPException(status_code=401, detail="Akun tidak lagi tersedia.")
    return dict(user)


def require_admin(request: Request, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] != "admin":
        log_security_event(
            "admin_access_denied",
            username=user["username"],
            ip=client_ip(request),
            path=request.url.path,
        )
        raise HTTPException(status_code=403, detail="Akses ini hanya untuk admin.")
    log_security_event(
        "admin_area_access",
        username=user["username"],
        ip=client_ip(request),
        path=request.url.path,
    )
    return user


def read_alert_file(max_lines: int = 1000) -> tuple[list[dict[str, Any]], bool]:
    if not ALERTS_PATH.is_file():
        return [], False
    try:
        with ALERTS_PATH.open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            end = stream.tell()
            chunk_size = 8192
            data = b""
            position = end
            while position > 0 and data.count(b"\n") <= max_lines:
                size = min(chunk_size, position)
                position -= size
                stream.seek(position)
                data = stream.read(size) + data
        lines = data.decode("utf-8", errors="replace").splitlines()[-max_lines:]
    except OSError:
        security_logger.exception("Tidak dapat membaca berkas alert Wazuh.")
        return [], False

    events: list[dict[str, Any]] = []
    for line in lines:
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            events.append(item)
    return events, True


def event_id(event: dict[str, Any]) -> str:
    identifier = event.get("id")
    if identifier:
        return str(identifier)
    payload = json.dumps(event, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def event_groups(event: dict[str, Any]) -> set[str]:
    groups = (event.get("rule") or {}).get("groups", [])
    if isinstance(groups, str):
        return {part.strip() for part in groups.split(",") if part.strip()}
    if isinstance(groups, list):
        return {str(part) for part in groups}
    return set()


def normalize_alert(event: dict[str, Any]) -> dict[str, Any]:
    rule = event.get("rule") or {}
    data = event.get("data") or {}
    agent = event.get("agent") or {}
    manager = event.get("manager") or {}
    try:
        level = int(rule.get("level", 0))
    except (TypeError, ValueError):
        level = 0
    return {
        "id": event_id(event),
        "timestamp": event.get("timestamp"),
        "level": level,
        "severity": severity_label(level),
        "rule_id": str(rule.get("id", "—")),
        "description": str(rule.get("description", "Event Wazuh")),
        "source_ip": str(data.get("srcip") or event.get("srcip") or "—"),
        "agent": str(agent.get("name") or manager.get("name") or "Wazuh manager"),
        "location": str(event.get("location") or data.get("url") or "—"),
        "groups": sorted(event_groups(event)),
        "full_log": str(event.get("full_log", ""))[:1200],
    }


def severity_label(level: int) -> str:
    if level >= 12:
        return "critical"
    if level >= 8:
        return "high"
    if level >= 4:
        return "medium"
    return "low"


def allowed_lab_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if not address.is_private or address.is_loopback or address.is_multicast or address.is_unspecified:
        return False
    allowlist = os.getenv("LAB_BLOCK_CIDRS", "172.29.0.0/24").split(",")
    excluded = {
        item.strip()
        for item in os.getenv(
            "LAB_EXCLUDED_IPS",
            "172.29.0.1,172.29.0.10,172.29.0.11,172.29.0.12,172.29.0.20,172.29.0.30,172.29.0.31",
        ).split(",")
        if item.strip()
    }
    if value in excluded:
        return False
    return any(
        address.version == network.version and address in network
        for entry in allowlist
        if (network := _parse_network(entry)) is not None
    )


def _parse_network(value: str) -> ipaddress.IPv4Network | ipaddress.IPv6Network | None:
    try:
        return ipaddress.ip_network(value.strip(), strict=False)
    except ValueError:
        return None


def check_file_source(label: str, env_name: str, default_path: str = "") -> dict[str, Any]:
    path = os.getenv(env_name, default_path)
    if not path:
        return {"name": label, "status": "not_configured", "detail": "Belum dikonfigurasi."}
    try:
        stat = Path(path).stat()
    except FileNotFoundError:
        return {"name": label, "status": "waiting", "detail": "Menunggu berkas log."}
    except OSError as exc:
        return {"name": label, "status": "error", "detail": str(exc)}
    age = max(0, int(datetime.now(timezone.utc).timestamp() - stat.st_mtime))
    return {
        "name": label,
        "status": "connected",
        "detail": f"Log tersedia · diperbarui {age} detik lalu",
        "last_updated_seconds": age,
    }


def check_fluentbit() -> dict[str, Any]:
    endpoint = os.getenv("FLUENTBIT_HEALTH_URL", "")
    if not endpoint:
        return {"name": "Fluent Bit", "status": "not_configured", "detail": "Belum dikonfigurasi."}
    request = urllib.request.Request(endpoint, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=1) as response:
            if response.status == 200:
                return {"name": "Fluent Bit", "status": "connected", "detail": "Health endpoint merespons."}
    except (urllib.error.URLError, TimeoutError, OSError):
        pass
    return {"name": "Fluent Bit", "status": "waiting", "detail": "Health endpoint belum merespons."}


def firewall_request(payload: dict[str, Any]) -> dict[str, Any]:
    if not FIREWALL_API_URL or not FIREWALL_API_TOKEN:
        raise RuntimeError("Firewall lab belum dikonfigurasi.")
    request = urllib.request.Request(
        f"{FIREWALL_API_URL}/api/blocks",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {FIREWALL_API_TOKEN}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=4) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Firewall lab tidak merespons: {exc}") from exc
    return result


def telegram_request(message: str) -> None:
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
        data=json.dumps({"chat_id": TELEGRAM_CHAT_ID, "text": message}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=6) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Telegram tidak merespons: {exc}") from exc
    if not result.get("ok"):
        raise RuntimeError("Telegram API menolak pengiriman notifikasi.")


def mark_alert_processed(identifier: str, response: str) -> bool:
    with get_db() as conn:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO processed_alerts (event_id, response) VALUES (?, ?)",
            (identifier, response),
        )
        return cursor.rowcount == 1


def prime_existing_alerts() -> None:
    events, available = read_alert_file()
    if not available:
        return
    with get_db() as conn:
        conn.executemany(
            "INSERT OR IGNORE INTO processed_alerts (event_id, response) VALUES (?, 'existing')",
            [(event_id(event),) for event in events],
        )


async def process_new_alerts() -> None:
    events, available = await asyncio.to_thread(read_alert_file)
    if not available:
        return
    for event in events:
        identifier = event_id(event)
        if not mark_alert_processed(identifier, "observed"):
            continue
        alert = normalize_alert(event)
        groups = set(alert["groups"])
        if alert["level"] < 8:
            continue
        if TELEGRAM_TOKEN and TELEGRAM_CHAT_ID:
            message = (
                f"SRS STORE SIEM: {alert['severity'].upper()} — {alert['description']} "
                f"(IP sumber: {alert['source_ip']}, rule {alert['rule_id']})"
            )
            try:
                await asyncio.to_thread(telegram_request, message)
                log_security_event("telegram_alert_sent", alert_id=identifier)
            except RuntimeError as exc:
                log_security_event("telegram_alert_failed", alert_id=identifier, reason=str(exc))
        if (
            AUTO_BLOCK_ENABLED
            and alert["level"] >= MIN_AUTO_BLOCK_LEVEL
            and "lab_auto_block" in groups
        ):
            source_ip = alert["source_ip"]
            if not allowed_lab_ip(source_ip):
                log_security_event(
                    "lab_auto_block_rejected",
                    alert_id=identifier,
                    source_ip=source_ip,
                    reason="Alamat tidak termasuk allowlist jaringan lab.",
                )
                continue
            try:
                result = await asyncio.to_thread(
                    firewall_request,
                    {
                        "ip_address": source_ip,
                        "alert_id": identifier,
                        "expires_in": AUTO_BLOCK_DURATION_SECONDS,
                    },
                )
                with get_db() as conn:
                    conn.execute(
                        "UPDATE processed_alerts SET response = ? WHERE event_id = ?",
                        (f"blocked:{source_ip}", identifier),
                    )
                log_security_event(
                    "lab_auto_block_applied",
                    alert_id=identifier,
                    source_ip=source_ip,
                    firewall_result=result,
                )
            except RuntimeError as exc:
                log_security_event(
                    "lab_auto_block_failed",
                    alert_id=identifier,
                    source_ip=source_ip,
                    reason=str(exc),
                )


async def alert_worker() -> None:
    while True:
        try:
            await process_new_alerts()
        except (sqlite3.Error, OSError, RuntimeError) as exc:
            security_logger.error("Pemrosesan alert gagal: %s", exc, exc_info=True)
        await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    prime_existing_alerts()
    worker = asyncio.create_task(alert_worker())
    try:
        yield
    finally:
        worker.cancel()
        try:
            await worker
        except asyncio.CancelledError:
            pass


app = FastAPI(title="SRS STORE SIEM", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


@app.get("/")
def serve_index():
    return FileResponse(BASE_DIR / "static" / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "srs-siem-console"}


@app.post("/api/auth/register", status_code=201)
def register(data: RegisterRequest, request: Request):
    with get_db() as conn:
        duplicate = conn.execute(
            "SELECT username FROM users WHERE username = ? OR email = ?",
            (data.username, data.email),
        ).fetchone()
        if duplicate:
            raise HTTPException(status_code=409, detail="Username atau email sudah terdaftar.")
        try:
            conn.execute(
                "INSERT INTO users (username, email, password_hash, role) VALUES (?, ?, ?, 'analyst')",
                (data.username, data.email, pwd_context.hash(data.password)),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Username atau email sudah terdaftar.") from exc
    log_security_event("register_success", username=data.username, ip=client_ip(request))
    return {"message": "Akun berhasil dibuat. Silakan masuk."}


@app.post("/api/auth/login")
def login(data: LoginRequest, request: Request):
    with get_db() as conn:
        user = conn.execute(
            "SELECT id, username, email, password_hash, role FROM users WHERE username = ?",
            (data.username.strip(),),
        ).fetchone()
        valid = bool(user and pwd_context.verify(data.password, user["password_hash"]))
        if not valid:
            log_security_event("login_failed", username=data.username.strip(), ip=client_ip(request))
            raise HTTPException(status_code=401, detail="Username atau password salah.")
    log_security_event("login_success", username=user["username"], role=user["role"], ip=client_ip(request))
    return {
        "access_token": create_token(user, "access", timedelta(minutes=ACCESS_TOKEN_MINUTES)),
        "refresh_token": create_token(user, "refresh", timedelta(days=REFRESH_TOKEN_DAYS)),
        "token_type": "bearer",
        "user": {"id": user["id"], "username": user["username"], "email": user["email"], "role": user["role"]},
    }


@app.post("/api/auth/refresh")
def refresh(request: Request):
    authorization = request.headers.get("Authorization", "")
    scheme, separator, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not separator:
        raise HTTPException(status_code=401, detail="Refresh token diperlukan.")
    claims = decode_token(token.strip(), expected_type="refresh")
    with get_db() as conn:
        user = conn.execute(
            "SELECT id, username, email, role FROM users WHERE id = ?", (claims.get("sub"),)
        ).fetchone()
    if user is None:
        raise HTTPException(status_code=401, detail="Akun tidak lagi tersedia.")
    return {"access_token": create_token(user, "access", timedelta(minutes=ACCESS_TOKEN_MINUTES))}


@app.get("/api/auth/me")
def me(user: dict[str, Any] = Depends(get_current_user)):
    return user


@app.get("/api/overview")
def overview(user: dict[str, Any] = Depends(get_current_user)):
    events, source_available = read_alert_file()
    sources = [
        check_file_source("Wazuh manager", "WAZUH_ALERTS_FILE", str(ALERTS_PATH)),
        check_file_source("Nginx", "NGINX_ACCESS_LOG"),
        check_file_source("MySQL", "MYSQL_ERROR_LOG"),
        check_fluentbit(),
    ]
    now = datetime.now(timezone.utc)
    alerts = [normalize_alert(event) for event in events]
    alerts_24h = []
    for alert in alerts:
        try:
            timestamp = datetime.fromisoformat(str(alert["timestamp"]).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        if now - timestamp <= timedelta(hours=24):
            alerts_24h.append(alert)
    severity_counts = {
        level: sum(alert["severity"] == level for alert in alerts_24h)
        for level in ("critical", "high", "medium", "low")
    }
    last_alert = alerts[-1] if alerts else None
    return {
        "source": "wazuh" if source_available else "unavailable",
        "source_label": "Wazuh manager" if source_available else "Wazuh belum tersambung",
        "alerts_24h": len(alerts_24h),
        "critical_24h": severity_counts["critical"],
        "high_24h": severity_counts["high"],
        "medium_24h": severity_counts["medium"],
        "last_alert": last_alert,
        "sources": sources,
        "auto_block_enabled": AUTO_BLOCK_ENABLED,
        "auto_block_min_level": MIN_AUTO_BLOCK_LEVEL,
        "telegram_configured": bool(TELEGRAM_TOKEN and TELEGRAM_CHAT_ID),
        "user": {"username": user["username"], "role": user["role"]},
    }


@app.get("/api/alerts")
def alerts(
    min_level: int = Query(0, ge=0, le=15),
    limit: int = Query(100, ge=1, le=500),
    user: dict[str, Any] = Depends(get_current_user),
):
    events, source_available = read_alert_file()
    result = [
        alert for alert in (normalize_alert(event) for event in reversed(events))
        if alert["level"] >= min_level
    ][:limit]
    return {"source": "wazuh" if source_available else "unavailable", "items": result, "count": len(result)}


@app.get("/api/admin/users")
def list_users(admin: dict[str, Any] = Depends(require_admin)):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, username, email, role, created_at FROM users ORDER BY created_at DESC"
        ).fetchall()
    return [dict(row) for row in rows]


@app.get("/api/firewall/blocks")
def firewall_blocks(admin: dict[str, Any] = Depends(require_admin)):
    if not FIREWALL_API_URL or not FIREWALL_API_TOKEN:
        return {"enabled": False, "items": [], "message": "Firewall lab belum dikonfigurasi."}
    request = urllib.request.Request(
        f"{FIREWALL_API_URL}/api/blocks",
        headers={"Authorization": f"Bearer {FIREWALL_API_TOKEN}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=4) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail=f"Firewall lab tidak merespons: {exc}") from exc
    return {"enabled": AUTO_BLOCK_ENABLED, **result}


@app.post("/api/admin/firewall/block")
def manual_block(
    data: BlockRequest,
    request: Request,
    admin: dict[str, Any] = Depends(require_admin),
):
    if not allowed_lab_ip(data.ip_address):
        log_security_event(
            "manual_block_rejected",
            username=admin["username"],
            ip=client_ip(request),
            target=data.ip_address,
            reason="Alamat tidak termasuk allowlist jaringan lab.",
        )
        raise HTTPException(status_code=400, detail="Hanya IP dalam jaringan lab yang boleh diblokir.")
    try:
        result = firewall_request({"ip_address": data.ip_address, "alert_id": "manual"})
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    log_security_event(
        "manual_block_applied",
        username=admin["username"],
        ip=client_ip(request),
        target=data.ip_address,
    )
    return result


@app.get("/metrics", response_class=PlainTextResponse)
def prometheus_metrics():
    events, source_available = read_alert_file()
    now = datetime.now(timezone.utc)
    counts = {name: 0 for name in ("critical", "high", "medium", "low")}
    recent_total = 0
    for event in events:
        alert = normalize_alert(event)
        try:
            timestamp = datetime.fromisoformat(str(alert["timestamp"]).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        if now - timestamp <= timedelta(hours=24):
            recent_total += 1
            counts[alert["severity"]] += 1
    lines = [
        "# HELP srs_wazuh_source_up Whether the Wazuh alert log is mounted.",
        "# TYPE srs_wazuh_source_up gauge",
        f"srs_wazuh_source_up {1 if source_available else 0}",
        "# HELP srs_wazuh_alerts_24h Alerts read from the Wazuh JSON log in the last 24 hours.",
        "# TYPE srs_wazuh_alerts_24h gauge",
        f"srs_wazuh_alerts_24h {recent_total}",
        "# HELP srs_wazuh_alerts_by_severity_24h Alerts by severity over the last 24 hours.",
        "# TYPE srs_wazuh_alerts_by_severity_24h gauge",
    ]
    lines.extend(
        f'srs_wazuh_alerts_by_severity_24h{{severity="{severity}"}} {count}'
        for severity, count in counts.items()
    )
    lines.extend([
        "# HELP srs_lab_auto_block_enabled Whether isolated lab auto-block is enabled.",
        "# TYPE srs_lab_auto_block_enabled gauge",
        f"srs_lab_auto_block_enabled {1 if AUTO_BLOCK_ENABLED else 0}",
    ])
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
