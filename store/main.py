"""SRS STORE e-commerce application, kept separate from the SIEM console."""

import io
import hashlib
import ipaddress
import hmac
import smtplib
import ssl
from email.errors import MessageError
from email.headerregistry import Address
from email.message import EmailMessage
import json
import logging
import os
import re
import secrets
import sqlite3
import uuid
from contextlib import contextmanager, asynccontextmanager, suppress
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from store import social
from starlette.concurrency import run_in_threadpool
from PIL import Image, ImageOps, UnidentifiedImageError
from fastapi.staticfiles import StaticFiles
from jose import JWTError, jwt
from openpyxl import Workbook
from passlib.context import CryptContext
from pydantic import BaseModel, Field, field_validator
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
STORE_DATA_DIR = Path(os.getenv("STORE_DATA_DIR", str(PROJECT_DIR / "store-data"))).resolve()
STORE_DB_PATH = Path(os.getenv("STORE_DB_PATH", str(STORE_DATA_DIR / "store.db"))).resolve()
PRODUCT_MEDIA_DIR = STORE_DATA_DIR / "media" / "products"
PROOF_MEDIA_DIR = STORE_DATA_DIR / "private" / "payment-proofs"
PRODUCT_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
PROOF_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
JWT_SECRET = os.getenv("JWT_SECRET", "")
if len(JWT_SECRET) < 32:
    raise RuntimeError("JWT_SECRET harus memiliki sedikitnya 32 karakter.")
ACCESS_TOKEN_MINUTES = 20
REFRESH_TOKEN_DAYS = 7
MAX_LOGIN_ATTEMPTS = 5
LOGIN_LOCK_MINUTES = 15
MAX_PRODUCT_IMAGE_BYTES = 5 * 1024 * 1024
MAX_PROOF_BYTES = 7 * 1024 * 1024
PASSWORDS = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")

store_logger = logging.getLogger("srs.store")
store_logger.setLevel(logging.INFO)
store_logger.propagate = False
if not store_logger.handlers:
    log_path = STORE_DATA_DIR / "store-security.log"
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s"))
    store_logger.addHandler(handler)


class EmailCodeInput(BaseModel):
    email: str = Field(min_length=5, max_length=120)


class RegisterInput(BaseModel):
    full_name: str = Field(min_length=2, max_length=80)
    username: str = Field(min_length=3, max_length=30, pattern=r"^[a-zA-Z0-9_]+$")
    email: str = Field(min_length=5, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    email_code: str = Field(pattern=r"^[0-9]{6}$")

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if len(normalized) < 2:
            raise ValueError("Nama lengkap harus memiliki sedikitnya 2 karakter.")
        return normalized

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            raise ValueError("Format email tidak valid.")
        if len(normalized) > 120:
            raise ValueError("Email maksimal 120 karakter.")
        local, domain = normalized.rsplit("@", 1)
        if ".." in local or local.startswith(".") or local.endswith("."):
            raise ValueError("Format alamat email tidak valid.")
        if domain in {"gmail.com", "googlemail.com"}:
            gmail_local = local.replace(".", "")
            if not 6 <= len(gmail_local) <= 30:
                raise ValueError("Alamat Gmail harus terdiri dari minimal 6 karakter.")
            if not re.fullmatch(r"[a-z0-9]+(?:\.[a-z0-9]+)*", local):
                raise ValueError("Format alamat Gmail tidak valid.")
        return normalized

    @field_validator("password")
    @classmethod
    def strong_password(cls, value: str) -> str:
        if not re.search(r"[A-Z]", value):
            raise ValueError("Password harus memiliki huruf kapital.")
        if not re.search(r"[a-z]", value):
            raise ValueError("Password harus memiliki huruf kecil.")
        if not re.search(r"\d", value):
            raise ValueError("Password harus memiliki angka.")
        if not re.search(r"[^\w\s]", value):
            raise ValueError("Password harus memiliki karakter khusus.")
        if re.search(r"(.)\1{3,}", value):
            raise ValueError("Password tidak boleh berisi karakter yang berulang terlalu banyak.")
        return value


class LoginInput(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=128)


class CartInput(BaseModel):
    quantity: int = Field(ge=1, le=99)


class CheckoutInput(BaseModel):
    recipient_name: str = Field(min_length=2, max_length=100)
    phone: str = Field(min_length=8, max_length=24)
    address: str = Field(min_length=10, max_length=500)
    notes: str = Field(default="", max_length=500)
    payment_method: Literal["qris", "card", "retail", "cod"] = "cod"

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, value: str) -> str:
        normalized = re.sub(r"[\s()+-]", "", value)
        if not normalized.isdigit() or not 8 <= len(normalized) <= 16:
            raise ValueError("Nomor telepon tidak valid.")
        return normalized


class ReviewInput(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str = Field(min_length=3, max_length=1000)


class OrderDecision(BaseModel):
    decision: str = Field(pattern=r"^(approve|reject)$")
    note: str = Field(default="", max_length=500)


class AccountStatus(BaseModel):
    active: bool


class AccountRole(BaseModel):
    role: str = Field(pattern=r"^(customer|seller|courier|admin)$")


class CourierAssignment(BaseModel):
    courier_id: int


class SellerAssignment(BaseModel):
    seller_id: int


class ChatMessageInput(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


class DemoPaymentConfirmInput(BaseModel):
    paid: Literal[True]


class TrackingUpdate(BaseModel):
    status: str = Field(pattern=r"^(packed|shipped|delivered)$")
    tracking_number: str = Field(default="", max_length=100)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_db():
    STORE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(STORE_DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SEED_PRODUCTS = (
    ("Mechanical Keyboard RGB", "Switch brown, hot-swappable, PBT keycaps.", 1299000, 25,
     "Periferal", "https://images.unsplash.com/photo-1587829741301-dc798b83add3?w=800"),
    ("Wireless Mouse Ergonomic", "Sensor 25K DPI, baterai hingga 70 jam.", 549000, 40,
     "Periferal", "https://images.unsplash.com/photo-1527864550417-7fd91fc51a46?w=800"),
    ('Monitor 27" 4K IPS', "144Hz, HDR400, USB-C 90W.", 4599000, 12,
     "Display", "https://images.unsplash.com/photo-1527443224154-c4a3942d3acf?w=800"),
    ("USB-C Hub 8-in-1", "HDMI 4K, SD card, ethernet, PD 100W.", 389000, 60,
     "Aksesoris", "https://images.unsplash.com/photo-1625842268584-8f3296236761?w=800"),
    ("SSD NVMe 1TB", "Read 7000MB/s, PCIe Gen4.", 1199000, 30,
     "Storage", "https://images.unsplash.com/photo-1597872200969-74b1c9c71491?w=800"),
    ("Webcam 4K HDR", "Auto-focus dengan mikrofon peredam bising.", 899000, 18,
     "Periferal", "https://images.unsplash.com/photo-1587826080692-f439cd0b70da?w=800"),
)


def init_db() -> None:
    with get_db() as conn:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(store_sessions)")}
        if columns and "device_key" not in columns:
            conn.execute("ALTER TABLE store_sessions ADD COLUMN device_key TEXT")
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS store_email_codes (
                email TEXT PRIMARY KEY,
                code_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                sent_at TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS store_users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                username TEXT NOT NULL UNIQUE,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'customer' CHECK (role IN ('customer', 'seller', 'courier', 'admin')),
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                failed_login_attempts INTEGER NOT NULL DEFAULT 0,
                locked_until TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS store_throttle (
                key TEXT PRIMARY KEY,
                failures INTEGER NOT NULL DEFAULT 0,
                window_start TEXT NOT NULL,
                blocked_until TEXT,
                strikes INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS store_user_avatars (
                user_id INTEGER PRIMARY KEY REFERENCES store_users(id) ON DELETE CASCADE,
                image BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS store_google_accounts (
                subject TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL UNIQUE REFERENCES store_users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS store_google_flow (
                digest TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                payload TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS store_sessions (
                session_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES store_users(id) ON DELETE CASCADE,
                expires_at TEXT NOT NULL,
                revoked_at TEXT,
                device_key TEXT
            );
            CREATE TABLE IF NOT EXISTS store_products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                price INTEGER NOT NULL CHECK (price >= 0),
                stock INTEGER NOT NULL DEFAULT 0 CHECK (stock >= 0),
                category TEXT NOT NULL,
                image_url TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS store_reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL REFERENCES store_products(id),
                user_id INTEGER NOT NULL REFERENCES store_users(id),
                rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
                comment TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(product_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS store_cart (
                user_id INTEGER NOT NULL REFERENCES store_users(id) ON DELETE CASCADE,
                product_id INTEGER NOT NULL REFERENCES store_products(id),
                quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 99),
                updated_at TEXT NOT NULL,
                PRIMARY KEY(user_id, product_id)
            );
            CREATE TABLE IF NOT EXISTS store_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_number TEXT NOT NULL UNIQUE,
                user_id INTEGER NOT NULL REFERENCES store_users(id),
                seller_id INTEGER REFERENCES store_users(id),
                courier_id INTEGER REFERENCES store_users(id),
                recipient_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                address TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                subtotal INTEGER NOT NULL CHECK (subtotal >= 0),
                payment_method TEXT NOT NULL DEFAULT 'cod'
                    CHECK (payment_method IN ('bank_transfer', 'virtual_account', 'e_wallet', 'qris', 'card', 'retail', 'cod')),
                payment_is_demo INTEGER NOT NULL DEFAULT 0 CHECK (payment_is_demo IN (0, 1)),
                payment_status TEXT NOT NULL DEFAULT 'pending' CHECK (payment_status IN ('pending', 'paid', 'failed', 'refunded')),
                status TEXT NOT NULL CHECK (status IN ('awaiting_payment', 'awaiting_proof', 'under_review', 'paid', 'packed', 'shipped', 'delivered', 'approved', 'rejected', 'cancelled')),
                tracking_number TEXT NOT NULL DEFAULT '',
                current_proof_id INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS store_order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES store_orders(id),
                product_id INTEGER REFERENCES store_products(id),
                product_name TEXT NOT NULL,
                unit_price INTEGER NOT NULL,
                quantity INTEGER NOT NULL,
                line_total INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS store_payment_proofs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES store_orders(id),
                file_name TEXT NOT NULL,
                uploaded_at TEXT NOT NULL,
                reviewed_by INTEGER REFERENCES store_users(id),
                decision TEXT NOT NULL DEFAULT 'pending' CHECK (decision IN ('pending', 'approved', 'rejected')),
                rejection_reason TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS store_order_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES store_orders(id),
                status TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_by INTEGER REFERENCES store_users(id),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS store_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER REFERENCES store_orders(id),
                sender_id INTEGER NOT NULL REFERENCES store_users(id),
                recipient_id INTEGER NOT NULL REFERENCES store_users(id),
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_store_orders_user ON store_orders(user_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_store_orders_status ON store_orders(status, created_at);
            CREATE INDEX IF NOT EXISTS idx_store_order_items_order ON store_order_items(order_id);
        """)

        migrations = {
            "store_users": (
                ("failed_login_attempts", "INTEGER NOT NULL DEFAULT 0"),
                ("locked_until", "TEXT"),
            ),
            "store_orders": (
                ("seller_id", "INTEGER"),
                ("courier_id", "INTEGER"),
                ("payment_method", "TEXT NOT NULL DEFAULT 'bank_transfer'"),
                ("payment_status", "TEXT NOT NULL DEFAULT 'pending'"),
                ("tracking_number", "TEXT NOT NULL DEFAULT ''"),
            ),
        }
        for table, columns in migrations.items():
            existing_columns = {
                row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            for column, definition in columns:
                if column not in existing_columns:
                    conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
                    )

        conn.execute("PRAGMA foreign_keys = OFF")
        users_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='store_users'"
        ).fetchone()[0]
        if "('customer', 'admin')" in users_sql:
            conn.executescript("""
                CREATE TABLE store_users_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    full_name TEXT NOT NULL,
                    username TEXT NOT NULL UNIQUE,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'customer'
                        CHECK (role IN ('customer', 'seller', 'courier', 'admin')),
                    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                    failed_login_attempts INTEGER NOT NULL DEFAULT 0,
                    locked_until TEXT,
                    created_at TEXT NOT NULL
                );
                INSERT INTO store_users_new
                    (id, full_name, username, email, password_hash, role, active,
                     failed_login_attempts, locked_until, created_at)
                SELECT id, full_name, username, email, password_hash,
                       role, active,
                       COALESCE(failed_login_attempts, 0), locked_until, created_at
                FROM store_users;
                DROP TABLE store_users;
                ALTER TABLE store_users_new RENAME TO store_users;
            """)

        conn.execute("BEGIN IMMEDIATE")
        order_columns = {row["name"] for row in conn.execute("PRAGMA table_info(store_orders)")}
        if "payment_is_demo" not in order_columns:
            migration_sql = """
                CREATE TABLE store_orders_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_number TEXT NOT NULL UNIQUE,
                    user_id INTEGER NOT NULL REFERENCES store_users(id),
                    seller_id INTEGER REFERENCES store_users(id),
                    courier_id INTEGER REFERENCES store_users(id),
                    recipient_name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    address TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    subtotal INTEGER NOT NULL CHECK (subtotal >= 0),
                    payment_method TEXT NOT NULL DEFAULT 'cod'
                        CHECK (payment_method IN ('bank_transfer', 'virtual_account', 'e_wallet', 'qris', 'card', 'retail', 'cod')),
                    payment_is_demo INTEGER NOT NULL DEFAULT 0 CHECK (payment_is_demo IN (0, 1)),
                    payment_status TEXT NOT NULL DEFAULT 'pending'
                        CHECK (payment_status IN ('pending', 'paid', 'failed', 'refunded')),
                    status TEXT NOT NULL
                        CHECK (status IN ('awaiting_payment', 'awaiting_proof', 'under_review',
                                          'paid', 'packed', 'shipped', 'delivered',
                                          'approved', 'rejected', 'cancelled')),
                    tracking_number TEXT NOT NULL DEFAULT '',
                    current_proof_id INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                INSERT INTO store_orders_new
                    (id, order_number, user_id, seller_id, courier_id,
                     recipient_name, phone, address, notes, subtotal,
                     payment_method, payment_is_demo, payment_status, status, tracking_number,
                     current_proof_id, created_at, updated_at)
                SELECT id, order_number, user_id,
                       seller_id, courier_id,
                       recipient_name, phone, address, notes, subtotal,
                       payment_method,
                       CASE WHEN payment_method IN ('virtual_account', 'e_wallet') THEN 1 ELSE 0 END,
                       CASE WHEN payment_method = 'bank_transfer' AND payment_status = 'pending'
                                 AND EXISTS (SELECT 1 FROM store_payment_proofs p
                                             WHERE p.id = store_orders.current_proof_id
                                               AND p.order_id = store_orders.id AND p.decision = 'approved')
                            THEN 'paid' ELSE payment_status END,
                       status,
                       COALESCE(tracking_number, ''),
                       current_proof_id, created_at, updated_at
                FROM store_orders;
                DROP TABLE store_orders;
                ALTER TABLE store_orders_new RENAME TO store_orders;
                CREATE INDEX idx_store_orders_user ON store_orders(user_id, created_at);
                CREATE INDEX idx_store_orders_status ON store_orders(status, created_at);
            """
            # executescript would implicitly commit and release the write lock.
            for statement in migration_sql.strip().rstrip(";").split(";"):
                conn.execute(statement)
        conn.commit()
        conn.execute("PRAGMA foreign_keys = ON")

        admin_username = os.getenv("INITIAL_ADMIN_USERNAME", "").strip()
        admin_password = os.getenv("INITIAL_ADMIN_PASSWORD", "")
        if admin_username and admin_password:
            existing = conn.execute(
                "SELECT id, role FROM store_users WHERE username = ?", (admin_username,)
            ).fetchone()
            if existing is None:
                conn.execute(
                    """INSERT INTO store_users
                       (full_name, username, email, password_hash, role, created_at)
                       VALUES (?, ?, ?, ?, 'admin', ?)""",
                    (
                        os.getenv("INITIAL_ADMIN_NAME", "SRS Store Admin"),
                        admin_username,
                        os.getenv("INITIAL_ADMIN_EMAIL", f"{admin_username}@local.invalid").lower(),
                        PASSWORDS.hash(admin_password),
                        utc_now(),
                    ),
                )
            elif existing["role"] != "admin":
                conn.execute("UPDATE store_users SET role = 'admin' WHERE id = ?", (existing["id"],))

        count = conn.execute("SELECT COUNT(*) FROM store_products").fetchone()[0]
        if count == 0:
            now = utc_now()
            conn.executemany(
                """INSERT INTO store_products
                   (name, description, price, stock, category, image_url, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                [(*product, now, now) for product in SEED_PRODUCTS],
            )


def log_store_event(event: str, **fields: Any) -> None:
    # `srcip` mirrors `ip` so Wazuh can correlate across distinct sources
    # (different_srcip) and display the source in its own UI.
    if "ip" in fields and "srcip" not in fields:
        fields["srcip"] = fields["ip"]
    record = {"timestamp": utc_now(), "event": event, **fields}
    store_logger.info(json.dumps(record, ensure_ascii=True, separators=(",", ":")))


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def issue_token(user_id: int, role: str, session_id: str, token_type: str, lifetime: timedelta) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({
        "sub": str(user_id),
        "role": role,
        "sid": session_id,
        "type": token_type,
        "iat": now,
        "exp": now + lifetime,
    }, JWT_SECRET, algorithm="HS256")


def issue_access(user: dict[str, Any], session_id: str) -> str:
    return issue_token(user["id"], user["role"], session_id, "access", timedelta(minutes=ACCESS_TOKEN_MINUTES))


THROTTLE_STEPS = (60, 300, 900, 3600)  # 1m, 5m, 15m, 1h — enforced per identity/device.
THROTTLE_WINDOW_SECONDS = 900
THROTTLE_STRIKE_EVERY = 8


def device_key(request: Request) -> str:
    """Stable-ish client key: an IP block is cheap to rotate, the device fingerprint is not."""
    signal = f"{request.headers.get('user-agent', '')[:256]}\0{request.headers.get('accept-language', '')[:64]}"
    return hashlib.sha256(signal.encode()).hexdigest()[:16]


def throttle_keys(request: Request, username: str) -> tuple[str, ...]:
    return (f"user:{username.strip().lower()}", f"dev:{device_key(request)}")


def throttle_retry_after(conn: sqlite3.Connection, keys: tuple[str, ...]) -> int:
    now = datetime.now(timezone.utc)
    rows = conn.execute(
        f"SELECT blocked_until FROM store_throttle WHERE key IN ({','.join('?' * len(keys))})", keys
    ).fetchall()
    remaining = 0
    for row in rows:
        if not row["blocked_until"]:
            continue
        until = datetime.fromisoformat(row["blocked_until"])
        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)
        remaining = max(remaining, int((until - now).total_seconds()))
    return remaining


def record_throttle_failure(conn: sqlite3.Connection, keys: tuple[str, ...]) -> int:
    """Escalate per key; returns the longest block in seconds (0 when not blocked)."""
    now = datetime.now(timezone.utc)
    longest = 0
    for key in keys:
        row = conn.execute(
            "SELECT failures, window_start, strikes FROM store_throttle WHERE key = ?", (key,)
        ).fetchone()
        window_start = datetime.fromisoformat(row["window_start"]) if row else now
        if window_start.tzinfo is None:
            window_start = window_start.replace(tzinfo=timezone.utc)
        failures = (row["failures"] if row and (now - window_start).total_seconds() <= THROTTLE_WINDOW_SECONDS else 0) + 1
        strikes = row["strikes"] if row else 0
        blocked_until = None
        if failures % THROTTLE_STRIKE_EVERY == 0:
            strikes += 1
            seconds = THROTTLE_STEPS[min(strikes - 1, len(THROTTLE_STEPS) - 1)]
            blocked_until = (now + timedelta(seconds=seconds)).isoformat()
            longest = max(longest, seconds)
        conn.execute(
            """INSERT INTO store_throttle (key, failures, window_start, blocked_until, strikes)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET failures = excluded.failures, window_start = excluded.window_start,
                 blocked_until = COALESCE(excluded.blocked_until, store_throttle.blocked_until),
                 strikes = excluded.strikes""",
            (key, failures, (window_start if failures > 1 else now).isoformat(), blocked_until, strikes),
        )
    return longest


def clear_throttle(conn: sqlite3.Connection, keys: tuple[str, ...]) -> None:
    conn.executemany("DELETE FROM store_throttle WHERE key = ?", [(key,) for key in keys])


def make_session(user: dict[str, Any], device: str = "") -> dict[str, str]:
    session_id = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_DAYS)
    with get_db() as conn:
        conn.execute(
            "INSERT INTO store_sessions (session_id, user_id, expires_at, device_key) VALUES (?, ?, ?, ?)",
            (session_id, user["id"], expires.isoformat(), device),
        )
    return {
        "access_token": issue_token(user["id"], user["role"], session_id, "access", timedelta(minutes=ACCESS_TOKEN_MINUTES)),
        "refresh_token": issue_token(user["id"], user["role"], session_id, "refresh", timedelta(days=REFRESH_TOKEN_DAYS)),
        "token_type": "bearer",
    }


def decode_token(token: str, *expected_types: str) -> dict[str, Any]:
    try:
        claims = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
    except JWTError as exc:
        raise HTTPException(status_code=401, detail="Sesi tidak valid atau telah kedaluwarsa.") from exc
    if claims.get("type") not in expected_types or not claims.get("sid") or not claims.get("sub"):
        raise HTTPException(status_code=401, detail="Jenis token tidak sesuai.")
    return claims


def bearer_token(request: Request) -> str:
    scheme, separator, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not separator or not token.strip():
        raise HTTPException(status_code=401, detail="Silakan masuk terlebih dahulu.")
    return token.strip()


def get_current_user(request: Request) -> dict[str, Any]:
    claims = decode_token(bearer_token(request), "access")
    current_device = device_key(request)
    with get_db() as conn:
        row = conn.execute(
            """SELECT u.id, u.full_name, u.username, u.email, u.role, u.active, s.device_key
               FROM store_users u JOIN store_sessions s ON s.user_id = u.id
               WHERE u.id = ? AND s.session_id = ? AND s.revoked_at IS NULL
                 AND s.expires_at > ?""",
            (claims.get("sub"), claims["sid"], utc_now()),
        ).fetchone()
        mismatch = row is not None and row["device_key"] and not hmac.compare_digest(row["device_key"], current_device)
        if row is not None and not row["device_key"]:
            conn.execute("UPDATE store_sessions SET device_key = ? WHERE session_id = ?", (current_device, claims["sid"]))
        if mismatch:
            # Commit the revocation in this transaction, then reject outside it: raising here
            # would roll the revocation back with the request.
            conn.execute("UPDATE store_sessions SET revoked_at = ? WHERE session_id = ?", (utc_now(), claims["sid"]))
            log_store_event("session_device_mismatch", username=row["username"], ip=client_ip(request))
    if mismatch:
        raise HTTPException(status_code=401, detail="Sesi tidak valid untuk perangkat ini. Silakan masuk lagi.")
    if row is None or not row["active"]:
        raise HTTPException(status_code=401, detail="Akun tidak aktif atau sesi sudah berakhir.")
    user = dict(row)
    user.pop("device_key", None)
    return user


def require_customer(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] != "customer":
        raise HTTPException(status_code=403, detail="Fitur ini khusus akun customer.")
    return user


def require_admin(request: Request, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] != "admin":
        log_store_event("admin_access_denied", username=user["username"], ip=client_ip(request), path=request.url.path)
        raise HTTPException(status_code=403, detail="Halaman ini hanya untuk admin.")
    log_store_event("admin_area_access", username=user["username"], ip=client_ip(request), path=request.url.path)
    return user


def require_role(*roles: str):
    def guarded(request: Request, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        if user["role"] not in roles:
            log_store_event("role_access_denied", username=user["username"], ip=client_ip(request), roles=list(roles))
            raise HTTPException(status_code=403, detail="Akun tidak memiliki hak akses untuk fitur ini.")
        return user
    return guarded


def product_public(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["average_rating"] = round(float(item.pop("average_rating") or 0), 1)
    item["review_count"] = int(item.pop("review_count") or 0)
    item.pop("active", None)
    return item


PRODUCT_SELECT = """
    SELECT p.*, AVG(r.rating) AS average_rating, COUNT(r.id) AS review_count
    FROM store_products p LEFT JOIN store_reviews r ON r.product_id = p.id
"""


def image_extension(contents: bytes) -> str | None:
    if contents.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if contents.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if len(contents) >= 12 and contents[:4] == b"RIFF" and contents[8:12] == b"WEBP":
        return ".webp"
    return None


async def save_product_image(upload: UploadFile | None) -> str | None:
    if upload is None or not upload.filename:
        return None
    data = await upload.read(MAX_PRODUCT_IMAGE_BYTES + 1)
    if len(data) > MAX_PRODUCT_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Foto produk terlalu besar (maksimal 5 MB).")
    extension = image_extension(data)
    if extension is None:
        raise HTTPException(status_code=415, detail="Foto produk harus berupa PNG, JPEG, atau WebP.")
    name = f"{uuid.uuid4().hex}{extension}"
    try:
        (PRODUCT_MEDIA_DIR / name).write_bytes(data)
    except OSError as exc:
        log_store_event("product_image_save_failed", reason=str(exc))
        raise HTTPException(status_code=500, detail="Foto produk gagal disimpan.") from exc
    return f"/media/products/{name}"


def validate_image_url(value: str) -> str:
    normalized = value.strip()
    if normalized and not (
        normalized.startswith("https://")
        or re.fullmatch(r"/media/products/[a-f0-9]{32}\.(?:png|jpg|webp)", normalized)
    ):
        raise HTTPException(status_code=422, detail="Foto harus berupa URL HTTPS atau foto yang diunggah.")
    return normalized


def order_summary(conn: sqlite3.Connection, order_id: int) -> dict[str, Any]:
    order = conn.execute(
        """SELECT o.*, u.username, u.email,
                  seller.full_name AS seller_name,
                  courier.full_name AS courier_name,
                  (SELECT file_name FROM store_payment_proofs WHERE id = o.current_proof_id) AS proof_file,
                  (SELECT decision FROM store_payment_proofs WHERE id = o.current_proof_id) AS proof_decision,
                  (SELECT rejection_reason FROM store_payment_proofs WHERE id = o.current_proof_id) AS rejection_reason
           FROM store_orders o
           JOIN store_users u ON u.id = o.user_id
           LEFT JOIN store_users seller ON seller.id = o.seller_id
           LEFT JOIN store_users courier ON courier.id = o.courier_id
           WHERE o.id = ?""",
        (order_id,),
    ).fetchone()
    if order is None:
        raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")
    result = dict(order)
    result["payment_is_demo"] = bool(result["payment_is_demo"])
    result["items"] = [
        dict(row) for row in conn.execute(
            "SELECT product_id, product_name, unit_price, quantity, line_total FROM store_order_items WHERE order_id = ?",
            (order_id,),
        ).fetchall()
    ]
    result["events"] = [
        dict(row) for row in conn.execute(
            """SELECT status, note, created_at FROM store_order_events
               WHERE order_id = ? ORDER BY created_at ASC, id ASC""",
            (order_id,),
        ).fetchall()
    ]
    result.pop("proof_file", None)
    return result


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="SRS STORE E-commerce", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="store-static")
app.mount("/media/products", StaticFiles(directory=PRODUCT_MEDIA_DIR), name="product-media")


@app.middleware("http")
async def store_response_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob: https:; connect-src 'self'; font-src 'self' data:; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
    )
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    elif response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/")
def home():
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "srs-store", "demo_payments": demo_payments_enabled()}


def demo_payments_enabled() -> bool:
    return os.getenv("STORE_DEMO_PAYMENTS", "false").lower() == "true"


@app.get("/api/payment-methods")
def payment_methods() -> list[dict[str, str | bool]]:
    demo = demo_payments_enabled()
    return [{"id": method, "enabled": method == "cod" or demo}
            for method in ("qris", "card", "retail", "cod")]


PLAINTEXT_RELAY_NAMES = {"mailpit", "localhost", "host.docker.internal"}


def plaintext_relay_allowed(host: str) -> bool:
    """Plain SMTP is only for a mail catcher on this machine or the lab network."""
    name = host.strip().lower().rstrip(".")
    if name in PLAINTEXT_RELAY_NAMES:
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False
    return address.is_loopback or (address.is_private and not address.is_unspecified)


def send_verification_email(email: str, code: str) -> None:
    host = os.getenv("SMTP_HOST", "").strip()
    sender = os.getenv("SMTP_FROM", "").strip()
    mode = os.getenv("SMTP_TLS_MODE", "").strip().lower() or "starttls"
    username = os.getenv("SMTP_USERNAME", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    try:
        port = int(os.getenv("SMTP_PORT", "").strip() or (465 if mode == "implicit" else 587))
        if not host or not sender or mode not in {"starttls", "implicit", "none"}:
            raise ValueError
        if mode == "none" and not plaintext_relay_allowed(host):
            # Never let a public provider downgrade to cleartext credentials.
            raise ValueError
        if not 1 <= port <= 65535 or bool(username) != bool(password):
            raise ValueError
        from_address = Address(addr_spec=sender)
        if not from_address.username or not from_address.domain:
            raise ValueError
    except (ValueError, MessageError):
        log_store_event("smtp_configuration_invalid")
        raise HTTPException(status_code=503, detail="Pengiriman kode email belum dikonfigurasi dengan benar. Hubungi pengelola toko.") from None

    try:
        to_address = Address(addr_spec=email)
    except (ValueError, MessageError):
        raise HTTPException(status_code=422, detail="Format alamat email tidak valid.") from None

    message = EmailMessage()
    message["Subject"] = "Kode verifikasi UMBRELLA STORE"
    message["From"], message["To"] = from_address, to_address
    message.set_content(f"Kode verifikasi Anda: {code}. Berlaku 10 menit. Jangan bagikan kode ini.")
    stage = "connect"
    try:
        context = ssl.create_default_context()
        if mode == "implicit":
            smtp = smtplib.SMTP_SSL(host, port, timeout=15, context=context)
        else:
            smtp = smtplib.SMTP(host, port, timeout=15)
        try:
            if mode == "starttls":
                stage = "starttls"
                smtp.starttls(context=context)
            if username:
                stage = "auth"
                smtp.login(username, password)
            stage = "send"
            smtp.send_message(message)
        finally:
            # A failed QUIT must not invalidate a message already accepted after DATA.
            with suppress(OSError, smtplib.SMTPException):
                smtp.quit()
            with suppress(OSError):
                smtp.close()
    except (OSError, smtplib.SMTPException, ValueError):
        # Provider responses can contain addresses, credentials, or message content.
        log_store_event("smtp_delivery_failed", stage=stage)
        raise HTTPException(status_code=503, detail="Kode belum dapat dikirim. Coba lagi nanti.") from None


def verification_code_digest(email: str, code: str) -> str:
    return hmac.digest(JWT_SECRET.encode(), f"store-signup-otp\0{email}\0{code}".encode(), "sha256").hex()


@app.exception_handler(RequestValidationError)
async def redact_signup_validation(request: Request, exc: RequestValidationError):
    if request.method == "POST" and request.scope.get("endpoint") is register:
        # FastAPI's default validation response can echo the submitted OTP or password.
        errors = [{key: error[key] for key in ("loc", "msg", "type")} for error in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errors})
    return await request_validation_exception_handler(request, exc)


@app.get("/api/auth/providers")
def auth_providers():
    smtp = all(os.getenv(key, "").strip() for key in ("SMTP_HOST", "SMTP_FROM"))
    return {"google": social.config() is not None, "smtp": smtp}


GOOGLE_COOKIE = "umbrella_google_flow"


def google_flow_add(conn, kind, payload):
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    conn.execute("DELETE FROM store_google_flow WHERE expires_at <= ?", (now.isoformat(),))
    lifetime = 300 if kind == "start" else 60
    conn.execute("INSERT INTO store_google_flow VALUES (?, ?, ?, ?)", (
        hashlib.sha256(token.encode()).hexdigest(), kind, json.dumps(payload),
        (now + timedelta(seconds=lifetime)).isoformat(),
    ))
    return token


def google_flow_take(token, kind):
    if not token or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    with get_db() as conn:
        row = conn.execute(
            "DELETE FROM store_google_flow WHERE digest=? AND kind=? AND expires_at>? RETURNING payload",
            (hashlib.sha256(token.encode()).hexdigest(), kind, utc_now()),
        ).fetchone()
        return json.loads(row[0]) if row else None


@app.get("/api/auth/google/start")
def google_start():
    settings = social.config()
    if not settings:
        raise HTTPException(503, "Masuk dengan Google belum dikonfigurasi.")
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    with get_db() as conn:
        token = google_flow_add(conn, "start", {"state": state, "nonce": nonce, "verifier": verifier})
    response = RedirectResponse(social.authorization(settings, state, nonce, verifier), 303)
    response.set_cookie(GOOGLE_COOKIE, token, max_age=300, secure=settings[3], httponly=True, samesite="lax", path="/api/auth/google")
    return response


@app.get("/api/auth/google/callback")
def google_callback(request: Request, state: str = "", code: str = ""):
    response = RedirectResponse("/?social=error", 303)
    settings = social.config()
    response.delete_cookie(GOOGLE_COOKIE, path="/api/auth/google")
    if not settings:
        return response
    flow = google_flow_take(request.cookies.get(GOOGLE_COOKIE), "start")
    if not flow or not state.isascii() or not hmac.compare_digest(flow["state"], state) or not 0 < len(code) <= 2048:
        return response
    try:
        claims = social.exchange(settings, code, flow["verifier"], flow["nonce"])
        if claims.get("email_verified") is not True or claims.get("nonce") != flow["nonce"]:
            return response
        email = claims["email"].strip().lower()
        subject = claims["sub"]
        if not 0 < len(subject) <= 255 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 120:
            return response
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            user = conn.execute("""SELECT u.id,u.active,u.role FROM store_users u
                JOIN store_google_accounts g ON g.user_id=u.id WHERE g.subject=?""", (subject,)).fetchone()
            if user:
                if not user["active"] or user["role"] != "customer":
                    return response
                user_id = user["id"]
            else:
                if conn.execute("SELECT id FROM store_users WHERE lower(email)=?", (email,)).fetchone():
                    return response  # Existing accounts are never linked by email alone.
                name = claims.get("name")
                name = " ".join(name.split())[:80] if isinstance(name, str) else ""
                username = "google_" + secrets.token_hex(8)
                user_id = conn.execute("""INSERT INTO store_users
                    (full_name,username,email,password_hash,created_at) VALUES (?,?,?,?,?)""",
                    (name or "Pembeli", username, email, PASSWORDS.hash(secrets.token_urlsafe(48)), utc_now())).lastrowid
                conn.execute("INSERT INTO store_google_accounts VALUES (?,?)", (subject, user_id))
                log_store_event("register_success", provider="google")
            token = google_flow_add(conn, "handoff", {"id": user_id})
        response = RedirectResponse("/?social=success", 303)
        response.set_cookie(GOOGLE_COOKIE, token, max_age=60, secure=settings[3], httponly=True, samesite="strict", path="/api/auth/google")
    except (OSError, ValueError, TypeError, KeyError, JWTError, sqlite3.Error):
        log_store_event("google_login_failed")
    return response


@app.post("/api/auth/google/session")
def google_session(request: Request, response: Response):
    flow = google_flow_take(request.cookies.get(GOOGLE_COOKIE), "handoff") if social.config() else None
    response.delete_cookie(GOOGLE_COOKIE, path="/api/auth/google")
    if not flow:
        raise HTTPException(401, "Sesi Google tidak tersedia.")
    with get_db() as conn:
        row = conn.execute("""SELECT id,full_name,username,email,role FROM store_users
            WHERE id=? AND active=1 AND role='customer'""", (flow["id"],)).fetchone()
    if not row:
        raise HTTPException(401, "Sesi Google tidak tersedia.")
    user = dict(row)
    log_store_event("login_success", provider="google")
    return {**make_session(user, device_key(request)), "user": user}


@app.post("/api/auth/email-code")
def request_email_code(data: EmailCodeInput):
    try:
        email = RegisterInput.clean_email(data.email)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = datetime.now(timezone.utc)
        existing = conn.execute("SELECT * FROM store_email_codes WHERE email = ?", (email,)).fetchone()
        if existing and datetime.fromisoformat(existing["sent_at"]) > now - timedelta(seconds=60):
            raise HTTPException(status_code=429, detail="Tunggu 60 detik sebelum meminta kode lagi.")
        if conn.execute("SELECT id FROM store_users WHERE email = ?", (email,)).fetchone():
            raise HTTPException(status_code=409, detail="Email sudah terdaftar. Silakan masuk.")
        code = f"{secrets.randbelow(1000000):06d}"
        digest = verification_code_digest(email, code)
        sent_at = datetime.now(timezone.utc)
        conn.execute(
            "INSERT OR REPLACE INTO store_email_codes (email, code_hash, expires_at, sent_at, attempts) VALUES (?, ?, ?, ?, 0)",
            (email, digest, (sent_at + timedelta(minutes=10)).isoformat(), sent_at.isoformat()),
        )
    # SMTP is network I/O; send it after the write transaction so a slow provider
    # cannot hold the store's write lock. A failed send restores the previous code
    # (or clears the row) so the 60-second cooldown cannot trap a user who needs a retry.
    try:
        send_verification_email(email, code)
    except HTTPException:
        with get_db() as conn:
            if existing:
                conn.execute(
                    "INSERT OR REPLACE INTO store_email_codes (email, code_hash, expires_at, sent_at, attempts) VALUES (?, ?, ?, ?, ?)",
                    (email, existing["code_hash"], existing["expires_at"], existing["sent_at"], existing["attempts"]),
                )
            else:
                conn.execute("DELETE FROM store_email_codes WHERE email = ? AND code_hash = ?", (email, digest))
        raise
    return {"message": "Kode verifikasi dikirim ke email Anda. Berlaku 10 menit."}


@app.post("/api/auth/register", status_code=201)
def register(data: RegisterInput, request: Request):
    invalid_code = False
    try:
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            code = conn.execute("SELECT * FROM store_email_codes WHERE email = ?", (data.email,)).fetchone()
            if code is None or code["attempts"] >= 5 or code["expires_at"] <= utc_now():
                raise HTTPException(status_code=422, detail="Minta kode email baru; kode belum tersedia atau sudah kedaluwarsa.")
            if not secrets.compare_digest(code["code_hash"], verification_code_digest(data.email, data.email_code)):
                conn.execute("UPDATE store_email_codes SET attempts = attempts + 1 WHERE email = ?", (data.email,))
                invalid_code = True
            else:
                cursor = conn.execute(
                """INSERT INTO store_users (full_name, username, email, password_hash, role, created_at)
                   VALUES (?, ?, ?, ?, 'customer', ?)""",
                (data.full_name, data.username, data.email, PASSWORDS.hash(data.password), utc_now()),
                )
                user_id = cursor.lastrowid
                conn.execute("DELETE FROM store_email_codes WHERE email = ?", (data.email,))
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Username atau email sudah terdaftar.") from exc
    if invalid_code:
        raise HTTPException(status_code=422, detail="Kode email salah. Maksimal 5 percobaan per kode.")
    log_store_event("register_success", username=data.username, ip=client_ip(request))
    return {"message": "Akun berhasil dibuat.", "user_id": user_id}


@app.post("/api/auth/login")
def login(data: LoginInput, request: Request):
    # Identity-first containment: rotating IPs or user agents must not reset the counter.
    keys = throttle_keys(request, data.username)
    with get_db() as conn:
        retry_after = throttle_retry_after(conn, keys)
    if retry_after:
        log_store_event("login_throttled", username=data.username.strip(), ip=client_ip(request),
                        retry_after=retry_after, scope="identity_or_device")
        raise HTTPException(status_code=429, detail="Terlalu banyak percobaan. Coba lagi nanti.",
                            headers={"Retry-After": str(retry_after)})
    with get_db() as conn:
        user = conn.execute(
            "SELECT id, full_name, username, email, password_hash, role, active FROM store_users WHERE username = ?",
            (data.username.strip(),),
        ).fetchone()
    if user is None:
        with get_db() as conn:
            blocked = record_throttle_failure(conn, keys)
        log_store_event("login_failed", username=data.username.strip(), ip=client_ip(request), unknown=True)
        if blocked:
            log_store_event("login_throttled", username=data.username.strip(), ip=client_ip(request),
                            retry_after=blocked, scope="identity_or_device")
            raise HTTPException(status_code=429, detail="Terlalu banyak percobaan. Coba lagi nanti.",
                                headers={"Retry-After": str(blocked)})
        raise HTTPException(status_code=401, detail="Username atau password salah.")
    with get_db() as conn:
        account = conn.execute(
            "SELECT failed_login_attempts, locked_until FROM store_users WHERE id = ?", (user["id"],)
        ).fetchone()
        locked_until = account["locked_until"] if account else None
        if locked_until:
            locked = datetime.fromisoformat(locked_until)
            if locked.tzinfo is None:
                locked = locked.replace(tzinfo=timezone.utc)
            if locked > datetime.now(timezone.utc):
                log_store_event("login_locked", username=user["username"], ip=client_ip(request))
                raise HTTPException(
                    status_code=423,
                    detail="Akun dikunci selama 15 menit karena terlalu banyak percobaan password.",
                )
            conn.execute(
                "UPDATE store_users SET failed_login_attempts = 0, locked_until = NULL WHERE id = ?",
                (user["id"],),
            )
    password_valid = user["active"] and PASSWORDS.verify(data.password, user["password_hash"])
    if not password_valid:
        with get_db() as conn:
            attempts = int(conn.execute(
                "SELECT failed_login_attempts FROM store_users WHERE id = ?", (user["id"],)
            ).fetchone()[0]) + 1
            lock_value = None
            if attempts >= MAX_LOGIN_ATTEMPTS:
                lock_value = (datetime.now(timezone.utc) + timedelta(minutes=LOGIN_LOCK_MINUTES)).isoformat()
            conn.execute(
                "UPDATE store_users SET failed_login_attempts = ?, locked_until = ? WHERE id = ?",
                (attempts, lock_value, user["id"]),
            )
            blocked = record_throttle_failure(conn, keys)
        if blocked:
            log_store_event("login_throttled", username=user["username"], ip=client_ip(request),
                            retry_after=blocked, scope="identity_or_device")
            raise HTTPException(status_code=429, detail="Terlalu banyak percobaan. Coba lagi nanti.",
                                headers={"Retry-After": str(blocked)})
        log_store_event(
            "login_failed",
            username=data.username.strip(),
            ip=client_ip(request),
            attempts=attempts,
        )
        if attempts >= MAX_LOGIN_ATTEMPTS:
            raise HTTPException(
                status_code=423,
                detail="Akun dikunci 15 menit setelah 5 percobaan password gagal.",
            )
        raise HTTPException(status_code=401, detail="Username atau password salah.")
    with get_db() as conn:
        conn.execute(
            "UPDATE store_users SET failed_login_attempts = 0, locked_until = NULL WHERE id = ?",
            (user["id"],),
        )
        clear_throttle(conn, keys)
    user_data = {key: user[key] for key in ("id", "full_name", "username", "email", "role")}
    session = make_session(user_data, device_key(request))
    log_store_event(
        "login_success",
        username=user["username"],
        role=user["role"],
        ip=client_ip(request),
    )
    return {**session, "user": user_data}


@app.post("/api/auth/refresh")
def refresh(request: Request):
    claims = decode_token(bearer_token(request), "refresh")
    with get_db() as conn:
        row = conn.execute(
            """SELECT u.id, u.full_name, u.username, u.email, u.role, u.active, s.device_key
               FROM store_users u JOIN store_sessions s ON s.user_id = u.id
               WHERE u.id = ? AND s.session_id = ? AND s.revoked_at IS NULL
                 AND s.expires_at > ?""",
            (claims.get("sub"), claims["sid"], utc_now()),
        ).fetchone()
    if row is None or not row["active"]:
        raise HTTPException(status_code=401, detail="Sesi sudah berakhir.")
    if row["device_key"] and not hmac.compare_digest(row["device_key"], device_key(request)):
        with get_db() as conn:
            conn.execute("UPDATE store_sessions SET revoked_at = ? WHERE session_id = ?", (utc_now(), claims["sid"]))
        log_store_event("session_device_mismatch", username=row["username"], ip=client_ip(request))
        raise HTTPException(status_code=401, detail="Sesi tidak valid untuk perangkat ini. Silakan masuk lagi.")
    user = dict(row)
    return {"access_token": issue_access(user, claims["sid"]), "token_type": "bearer"}


@app.get("/api/auth/me")
def me(user: dict[str, Any] = Depends(get_current_user)):
    return {key: user[key] for key in ("id", "full_name", "username", "email", "role")}


MAX_AVATAR_BYTES = 3 * 1024 * 1024


def normalize_avatar(raw: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as source:
            if source.width * source.height > 16_000_000:
                raise HTTPException(413, "Resolusi foto profil terlalu besar.")
            photo = ImageOps.fit(ImageOps.exif_transpose(source).convert("RGB"), (256, 256))
            output = io.BytesIO()
            photo.save(output, format="WEBP", quality=85)
            return output.getvalue()
    except Image.DecompressionBombError as exc:
        raise HTTPException(413, "Resolusi foto profil terlalu besar.") from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise HTTPException(415, "Pilih foto JPG, PNG, atau WebP yang valid.") from exc


@app.get("/api/auth/me/avatar")
def get_avatar(user: dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        row = conn.execute("SELECT image FROM store_user_avatars WHERE user_id = ?", (user["id"],)).fetchone()
    if row is None:
        raise HTTPException(404, "Belum ada foto profil.")
    return Response(row["image"], media_type="image/webp")


@app.put("/api/auth/me/avatar")
async def put_avatar(request: Request, user: dict[str, Any] = Depends(get_current_user)):
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_AVATAR_BYTES:
            raise HTTPException(413, "Foto profil maksimal 3 MB.")
        raw.extend(chunk)
    await run_in_threadpool(save_avatar, user["id"], bytes(raw))
    return {"message": "Foto profil disimpan."}


def save_avatar(user_id: int, raw: bytes) -> None:
    image = normalize_avatar(raw)
    with get_db() as conn:
        conn.execute(
            """INSERT INTO store_user_avatars (user_id, image) VALUES (?, ?)
               ON CONFLICT(user_id) DO UPDATE SET image = excluded.image""",
            (user_id, image),
        )


@app.delete("/api/auth/me/avatar")
def delete_avatar(user: dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        conn.execute("DELETE FROM store_user_avatars WHERE user_id = ?", (user["id"],))
    return {"message": "Foto profil dihapus."}


@app.post("/api/auth/logout")
def logout(request: Request):
    # Logout alone accepts the refresh token so an expired access token cannot
    # leave a still-valid session behind.
    claims = decode_token(bearer_token(request), "access", "refresh")
    with get_db() as conn:
        revoked = conn.execute(
            """UPDATE store_sessions SET revoked_at = ?
               WHERE session_id = ? AND user_id = ? AND revoked_at IS NULL""",
            (utc_now(), claims["sid"], claims["sub"]),
        ).rowcount
        user = conn.execute("SELECT username FROM store_users WHERE id = ?", (claims["sub"],)).fetchone() if revoked else None
    if user:
        log_store_event("logout", username=user["username"], ip=client_ip(request))
    return {"message": "Anda sudah keluar."}


@app.get("/api/products")
def list_products(
    search: str = Query("", max_length=100),
    category: str = Query("", max_length=60),
    limit: int | None = Query(None, ge=1, le=100),
):
    query = PRODUCT_SELECT + " WHERE p.active = 1"
    params: list[Any] = []
    if search.strip():
        query += " AND (p.name LIKE ? OR p.description LIKE ?)"
        term = f"%{search.strip()}%"
        params.extend([term, term])
    if category.strip():
        query += " AND p.category = ?"
        params.append(category.strip())
    query += " GROUP BY p.id ORDER BY p.created_at DESC, p.id DESC"
    if limit is not None:
        query += " LIMIT ?"
        params.append(limit)
    with get_db() as conn:
        rows = conn.execute(query, params).fetchall()
    return {"items": [product_public(row) for row in rows]}


@app.get("/api/categories")
def list_categories():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT DISTINCT category FROM store_products WHERE active = 1 ORDER BY category"
        ).fetchall()
    return [row["category"] for row in rows]


@app.get("/api/products/{product_id}")
def product_detail(product_id: int):
    with get_db() as conn:
        row = conn.execute(PRODUCT_SELECT + " WHERE p.id = ? AND p.active = 1 GROUP BY p.id", (product_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Produk tidak ditemukan.")
        product = product_public(row)
        product["reviews"] = [
            dict(review) for review in conn.execute(
                """SELECT r.rating, r.comment, r.created_at, u.full_name
                   FROM store_reviews r JOIN store_users u ON u.id = r.user_id
                   WHERE r.product_id = ? ORDER BY r.created_at DESC LIMIT 50""",
                (product_id,),
            ).fetchall()
        ]
    return product


@app.post("/api/products/{product_id}/reviews", status_code=201)
def add_review(
    product_id: int,
    data: ReviewInput,
    user: dict[str, Any] = Depends(require_customer),
):
    with get_db() as conn:
        purchased = conn.execute(
            """SELECT 1 FROM store_orders o JOIN store_order_items i ON i.order_id = o.id
               WHERE o.user_id = ? AND i.product_id = ? AND o.payment_status = 'paid'
                 AND o.status IN ('approved', 'delivered')
               LIMIT 1""",
            (user["id"], product_id),
        ).fetchone()
        if not purchased:
            raise HTTPException(status_code=403, detail="Ulasan hanya tersedia untuk produk yang sudah dibeli dan disetujui.")
        try:
            conn.execute(
                """INSERT INTO store_reviews (product_id, user_id, rating, comment, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (product_id, user["id"], data.rating, data.comment.strip(), utc_now()),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Kamu sudah mengulas produk ini.") from exc
    return {"message": "Ulasan berhasil dikirim."}


@app.get("/api/cart")
def get_cart(user: dict[str, Any] = Depends(require_customer)):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT c.product_id, c.quantity, p.name, p.price, p.stock, p.image_url,
                      c.quantity * p.price AS line_total
               FROM store_cart c JOIN store_products p ON p.id = c.product_id
               WHERE c.user_id = ? AND p.active = 1 ORDER BY c.updated_at DESC""",
            (user["id"],),
        ).fetchall()
    items = [dict(row) for row in rows]
    return {"items": items, "subtotal": sum(item["line_total"] for item in items)}


@app.put("/api/cart/items/{product_id}")
def set_cart_item(
    product_id: int,
    data: CartInput,
    user: dict[str, Any] = Depends(require_customer),
):
    with get_db() as conn:
        product = conn.execute(
            "SELECT id, stock FROM store_products WHERE id = ? AND active = 1", (product_id,)
        ).fetchone()
        if product is None:
            raise HTTPException(status_code=404, detail="Produk tidak tersedia.")
        if data.quantity > product["stock"]:
            raise HTTPException(status_code=409, detail="Jumlah melebihi stok tersedia.")
        conn.execute(
            """INSERT INTO store_cart (user_id, product_id, quantity, updated_at) VALUES (?, ?, ?, ?)
               ON CONFLICT(user_id, product_id) DO UPDATE SET quantity = excluded.quantity, updated_at = excluded.updated_at""",
            (user["id"], product_id, data.quantity, utc_now()),
        )
    return {"message": "Keranjang diperbarui."}


@app.delete("/api/cart/items/{product_id}")
def remove_cart_item(product_id: int, user: dict[str, Any] = Depends(require_customer)):
    with get_db() as conn:
        conn.execute("DELETE FROM store_cart WHERE user_id = ? AND product_id = ?", (user["id"], product_id))
    return {"message": "Produk dihapus dari keranjang."}


@app.post("/api/checkout", status_code=201)
def checkout(data: CheckoutInput, user: dict[str, Any] = Depends(require_customer)):
    is_demo = data.payment_method != "cod"
    if is_demo and not demo_payments_enabled():
        raise HTTPException(status_code=422, detail="Metode pembayaran ini belum tersedia. Pilih COD.")
    status = "awaiting_payment" if is_demo else "approved"
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        items = conn.execute(
            """SELECT p.id, p.name, p.price, p.stock, c.quantity FROM store_cart c
               JOIN store_products p ON p.id = c.product_id
               WHERE c.user_id = ? AND p.active = 1 ORDER BY p.id""",
            (user["id"],),
        ).fetchall()
        if not items:
            raise HTTPException(status_code=400, detail="Keranjang masih kosong.")
        for item in items:
            if item["quantity"] > item["stock"]:
                raise HTTPException(status_code=409, detail=f"Stok {item['name']} tidak mencukupi.")
        subtotal = sum(item["price"] * item["quantity"] for item in items)
        now = utc_now()
        order_number = f"SRS-{datetime.now(timezone.utc):%y%m%d}-{secrets.token_hex(3).upper()}"
        cursor = conn.execute(
            """INSERT INTO store_orders
               (order_number, user_id, recipient_name, phone, address, notes, subtotal,
                payment_method, payment_is_demo, payment_status, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)""",
            (order_number, user["id"], data.recipient_name.strip(), data.phone, data.address.strip(),
             data.notes.strip(), subtotal, data.payment_method, is_demo, status, now, now),
        )
        order_id = cursor.lastrowid
        for item in items:
            updated = conn.execute(
                "UPDATE store_products SET stock = stock - ? WHERE id = ? AND stock >= ?",
                (item["quantity"], item["id"], item["quantity"]),
            )
            if updated.rowcount != 1:
                raise HTTPException(status_code=409, detail=f"Stok {item['name']} berubah. Coba checkout kembali.")
            conn.execute(
                """INSERT INTO store_order_items
                   (order_id, product_id, product_name, unit_price, quantity, line_total)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (order_id, item["id"], item["name"], item["price"], item["quantity"], item["price"] * item["quantity"]),
            )
        conn.execute(
            "INSERT INTO store_order_events (order_id, status, note, created_by, created_at) VALUES (?, ?, ?, ?, ?)",
            (order_id, status,
             "Pesanan demo dibuat; tidak ada pembayaran uang nyata."
             if is_demo else "Pesanan COD dibuat; pembayaran dilakukan saat barang diterima.",
             user["id"], now),
        )
        conn.execute("DELETE FROM store_cart WHERE user_id = ?", (user["id"],))
        result = order_summary(conn, order_id)
    return result


@app.get("/api/orders")
def customer_orders(user: dict[str, Any] = Depends(require_customer)):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id FROM store_orders WHERE user_id = ? ORDER BY created_at DESC", (user["id"],)
        ).fetchall()
        result = [order_summary(conn, row["id"]) for row in rows]
    return {"items": result}


@app.get("/api/orders/{order_id}")
def customer_order(order_id: int, user: dict[str, Any] = Depends(require_customer)):
    with get_db() as conn:
        row = conn.execute(
            "SELECT id FROM store_orders WHERE id = ? AND user_id = ?", (order_id, user["id"])
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")
        return order_summary(conn, order_id)


@app.post("/api/orders/{order_id}/proof", status_code=201)
async def upload_payment_proof(
    order_id: int,
    file: UploadFile = File(...),
    user: dict[str, Any] = Depends(require_customer),
):
    data = await file.read(MAX_PROOF_BYTES + 1)
    if len(data) > MAX_PROOF_BYTES:
        raise HTTPException(status_code=413, detail="Bukti pembayaran maksimal 7 MB.")
    extension = image_extension(data)
    if data.startswith(b"%PDF-"):
        extension = ".pdf"
    if extension is None:
        raise HTTPException(status_code=415, detail="Bukti pembayaran harus berupa PDF, PNG, JPEG, atau WebP.")
    file_name = f"{uuid.uuid4().hex}{extension}"
    try:
        (PROOF_MEDIA_DIR / file_name).write_bytes(data)
    except OSError as exc:
        log_store_event("payment_proof_save_failed", order_id=order_id, reason=str(exc))
        raise HTTPException(status_code=500, detail="Bukti pembayaran gagal disimpan.") from exc
    try:
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            order = conn.execute(
                "SELECT payment_method, status FROM store_orders WHERE id = ? AND user_id = ?", (order_id, user["id"])
            ).fetchone()
            if order is None:
                raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")
            if order["payment_method"] != "bank_transfer" or order["status"] not in ("awaiting_proof", "rejected"):
                raise HTTPException(status_code=409, detail="Pesanan ini tidak menerima unggahan bukti baru.")
            cursor = conn.execute(
                """INSERT INTO store_payment_proofs (order_id, file_name, uploaded_at)
                   VALUES (?, ?, ?)""",
                (order_id, file_name, utc_now()),
            )
            conn.execute(
                """UPDATE store_orders SET current_proof_id = ?, status = 'under_review', updated_at = ?
                   WHERE id = ?""",
                (cursor.lastrowid, utc_now(), order_id),
            )
    except Exception:
        (PROOF_MEDIA_DIR / file_name).unlink(missing_ok=True)
        raise
    log_store_event("payment_proof_uploaded", username=user["username"], order_id=order_id)
    return {"message": "Bukti pembayaran diterima dan menunggu verifikasi admin."}


@app.get("/api/orders/{order_id}/proof")
def get_payment_proof(
    order_id: int,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        row = conn.execute(
            """SELECT o.user_id, p.file_name FROM store_orders o
               LEFT JOIN store_payment_proofs p ON p.id = o.current_proof_id WHERE o.id = ?""",
            (order_id,),
        ).fetchone()
    if row is None or (user["role"] != "admin" and row["user_id"] != user["id"]):
        raise HTTPException(status_code=404, detail="Bukti pembayaran tidak ditemukan.")
    if user["role"] == "admin":
        log_store_event("admin_payment_proof_viewed", username=user["username"], ip=client_ip(request), order_id=order_id)
    if not row["file_name"]:
        raise HTTPException(status_code=404, detail="Bukti pembayaran belum diunggah.")
    path = PROOF_MEDIA_DIR / row["file_name"]
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Berkas bukti pembayaran tidak tersedia.")
    media_type = "application/pdf" if path.suffix == ".pdf" else f"image/{'jpeg' if path.suffix == '.jpg' else path.suffix[1:]}"
    return FileResponse(path, media_type=media_type, filename=path.name)


@app.post("/api/orders/{order_id}/pay", summary="Simulate payment (demo only)")
def confirm_demo_payment(
    order_id: int,
    data: DemoPaymentConfirmInput,
    request: Request,
    user: dict[str, Any] = Depends(require_customer),
):
    """Simulate a payment on a demo order; this is not a provider confirmation."""
    if not demo_payments_enabled():
        raise HTTPException(status_code=403, detail="Pembayaran demo dinonaktifkan.")
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        order = conn.execute(
            "SELECT payment_method, payment_is_demo, payment_status, status FROM store_orders WHERE id = ? AND user_id = ?",
            (order_id, user["id"]),
        ).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")
        if not order["payment_is_demo"] or order["payment_method"] in ("cod", "bank_transfer"):
            raise HTTPException(status_code=409, detail="Hanya pesanan demo yang dapat memakai simulasi pembayaran.")
        if order["payment_status"] == "paid":
            return order_summary(conn, order_id)
        if order["status"] != "awaiting_payment" or order["payment_status"] != "pending":
            raise HTTPException(status_code=409, detail="Pesanan tidak dapat menerima pembayaran ini.")
        now = utc_now()
        conn.execute(
            """UPDATE store_orders SET payment_status = 'paid', status = 'approved',
               updated_at = ? WHERE id = ?""",
            (now, order_id),
        )
        conn.execute(
            "INSERT INTO store_order_events (order_id, status, note, created_by, created_at) VALUES (?, ?, ?, ?, ?)",
            (order_id, "paid", "Pembayaran dikonfirmasi otomatis oleh sistem demo.", user["id"], now),
        )
        result = order_summary(conn, order_id)
    log_store_event("demo_payment_completed", username=user["username"], ip=client_ip(request), order_id=order_id)
    return result


@app.patch("/api/orders/{order_id}/tracking")
def update_tracking(
    order_id: int,
    data: TrackingUpdate,
    request: Request,
    user: dict[str, Any] = Depends(require_role("seller", "courier", "admin")),
):
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        order = conn.execute(
            "SELECT seller_id, courier_id, status FROM store_orders WHERE id = ?", (order_id,)
        ).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")
        transitions = {"approved": "packed", "paid": "packed", "packed": "shipped", "shipped": "delivered"}
        if transitions.get(order["status"]) != data.status:
            raise HTTPException(status_code=409, detail="Perubahan status tidak sesuai urutan pengiriman.")
        if user["role"] == "seller":
            if order["seller_id"] != user["id"]:
                raise HTTPException(status_code=403, detail="Pesanan tidak ditugaskan kepada penjual ini.")
            if data.status != "packed" or order["status"] not in ("approved", "paid"):
                raise HTTPException(status_code=409, detail="Penjual hanya dapat mengemas pesanan yang disetujui.")
        if user["role"] == "courier":
            if order["courier_id"] != user["id"]:
                raise HTTPException(status_code=403, detail="Pesanan tidak ditugaskan kepada kurir ini.")
            valid_transition = (
                (data.status == "shipped" and order["status"] == "packed")
                or (data.status == "delivered" and order["status"] == "shipped")
            )
            if not valid_transition:
                raise HTTPException(status_code=409, detail="Perubahan status tidak sesuai urutan pengiriman.")
        if data.status == "shipped" and not data.tracking_number.strip():
            raise HTTPException(status_code=422, detail="Nomor resi wajib diisi saat pesanan dikirim.")
        now = utc_now()
        conn.execute(
            """UPDATE store_orders
               SET status = ?,
                   tracking_number = CASE WHEN ? = '' THEN tracking_number ELSE ? END,
                   payment_status = CASE WHEN ? = 'delivered' AND payment_method = 'cod' THEN 'paid' ELSE payment_status END,
                   updated_at = ?
               WHERE id = ?""",
            (data.status, data.tracking_number.strip(), data.tracking_number.strip(), data.status, now, order_id),
        )
        conn.execute(
            "INSERT INTO store_order_events (order_id, status, note, created_by, created_at) VALUES (?, ?, ?, ?, ?)",
            (order_id, data.status, f"Nomor resi: {data.tracking_number.strip()}" if data.tracking_number.strip() else "Status pengiriman diperbarui.", user["id"], now),
        )
    log_store_event("order_status_updated", username=user["username"], ip=client_ip(request), order_id=order_id, status=data.status)
    with get_db() as conn:
        return order_summary(conn, order_id)


@app.patch("/api/admin/orders/{order_id}/courier")
def assign_courier(
    order_id: int,
    data: CourierAssignment,
    request: Request,
    admin: dict[str, Any] = Depends(require_admin),
):
    with get_db() as conn:
        order = conn.execute("SELECT id FROM store_orders WHERE id = ?", (order_id,)).fetchone()
        courier = conn.execute(
            "SELECT id, active FROM store_users WHERE id = ? AND role = 'courier'",
            (data.courier_id,),
        ).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")
        if courier is None or not courier["active"]:
            raise HTTPException(status_code=404, detail="Kurir tidak ditemukan atau tidak aktif.")
        now = utc_now()
        conn.execute(
            "UPDATE store_orders SET courier_id = ?, updated_at = ? WHERE id = ?",
            (data.courier_id, now, order_id),
        )
        conn.execute(
            "INSERT INTO store_order_events (order_id, status, note, created_by, created_at) VALUES (?, ?, ?, ?, ?)",
            (order_id, "courier_assigned", "Kurir ditugaskan.", admin["id"], now),
        )
    log_store_event("courier_assigned", username=admin["username"], ip=client_ip(request), order_id=order_id, courier_id=data.courier_id)
    with get_db() as conn:
        return order_summary(conn, order_id)


@app.patch("/api/admin/orders/{order_id}/seller")
def assign_seller(
    order_id: int,
    data: SellerAssignment,
    request: Request,
    admin: dict[str, Any] = Depends(require_admin),
):
    with get_db() as conn:
        order = conn.execute("SELECT id FROM store_orders WHERE id = ?", (order_id,)).fetchone()
        seller = conn.execute(
            "SELECT id, active FROM store_users WHERE id = ? AND role = 'seller'",
            (data.seller_id,),
        ).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")
        if seller is None or not seller["active"]:
            raise HTTPException(status_code=404, detail="Penjual tidak ditemukan atau tidak aktif.")
        now = utc_now()
        conn.execute(
            "UPDATE store_orders SET seller_id = ?, updated_at = ? WHERE id = ?",
            (data.seller_id, now, order_id),
        )
        conn.execute(
            "INSERT INTO store_order_events (order_id, status, note, created_by, created_at) VALUES (?, ?, ?, ?, ?)",
            (order_id, "seller_assigned", "Penjual ditugaskan.", admin["id"], now),
        )
    log_store_event("seller_assigned", username=admin["username"], ip=client_ip(request), order_id=order_id, seller_id=data.seller_id)
    with get_db() as conn:
        return order_summary(conn, order_id)


@app.get("/api/orders/{order_id}/messages")
def get_order_messages(
    order_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        order = conn.execute("SELECT user_id, seller_id, courier_id FROM store_orders WHERE id = ?", (order_id,)).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")
        if user["id"] not in (order["user_id"], order["seller_id"], order["courier_id"]):
            raise HTTPException(status_code=403, detail="Pesanan ini tidak dapat diakses oleh akun ini.")
        rows = conn.execute(
            """SELECT m.id, m.sender_id, m.recipient_id, m.message, m.created_at,
                      s.full_name AS sender_name
               FROM store_messages m JOIN store_users s ON s.id = m.sender_id
               WHERE m.order_id = ? ORDER BY m.created_at ASC, m.id ASC""",
            (order_id,),
        ).fetchall()
    return {"items": [dict(row) for row in rows]}


@app.post("/api/orders/{order_id}/messages", status_code=201)
def send_order_message(
    order_id: int,
    data: ChatMessageInput,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        order = conn.execute(
            "SELECT user_id, seller_id, courier_id FROM store_orders WHERE id = ?", (order_id,)
        ).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")
        participant_ids = {value for value in (order["user_id"], order["seller_id"], order["courier_id"]) if value}
        if user["role"] != "admin" and user["id"] not in participant_ids:
            raise HTTPException(status_code=403, detail="Pesanan ini tidak dapat diakses oleh akun ini.")
        if user["id"] == order["user_id"]:
            recipients = [value for value in (order["seller_id"], order["courier_id"]) if value]
        else:
            recipients = [order["user_id"]]
        if not recipients:
            raise HTTPException(
                status_code=409,
                detail="Penjual atau kurir belum ditugaskan ke pesanan ini.",
            )
        conn.executemany(
            "INSERT INTO store_messages (order_id, sender_id, recipient_id, message, created_at) VALUES (?, ?, ?, ?, ?)",
            [(order_id, user["id"], recipient, data.message.strip(), utc_now()) for recipient in recipients],
        )
    return {"message": "Pesan dikirim."}


@app.get("/api/work/orders")
def work_orders(user: dict[str, Any] = Depends(require_role("seller", "courier", "admin"))):
    with get_db() as conn:
        if user["role"] == "courier":
            rows = conn.execute(
                """SELECT id FROM store_orders
                   WHERE courier_id = ? AND status NOT IN ('cancelled', 'rejected')
                   ORDER BY created_at DESC""",
                (user["id"],),
            ).fetchall()
        elif user["role"] == "seller":
            rows = conn.execute(
                """SELECT id FROM store_orders
                   WHERE seller_id = ? AND (payment_status = 'paid' OR payment_method = 'cod')
                     AND status NOT IN ('cancelled', 'rejected')
                   ORDER BY created_at DESC""",
                (user["id"],),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id FROM store_orders ORDER BY created_at DESC"
            ).fetchall()
        return {
            "items": [order_summary(conn, row["id"]) for row in rows]
        }


@app.get("/api/admin/products")
def admin_products(admin: dict[str, Any] = Depends(require_admin)):
    with get_db() as conn:
        rows = conn.execute(PRODUCT_SELECT + " GROUP BY p.id ORDER BY p.active DESC, p.id DESC").fetchall()
    result = [product_public(row) for row in rows]
    for item, row in zip(result, rows):
        item["active"] = bool(row["active"])
    return {"items": result}


def product_values(name: str, description: str, price: int, stock: int, category: str, image_url: str) -> tuple[str, str, int, int, str, str]:
    clean_name = " ".join(name.split())
    clean_category = " ".join(category.split())
    if not 2 <= len(clean_name) <= 120:
        raise HTTPException(status_code=422, detail="Nama produk harus 2–120 karakter.")
    if not description.strip() or len(description) > 2000:
        raise HTTPException(status_code=422, detail="Deskripsi produk wajib diisi (maksimal 2000 karakter).")
    if price < 0 or price > 2_000_000_000:
        raise HTTPException(status_code=422, detail="Harga produk tidak valid.")
    if stock < 0 or stock > 1_000_000:
        raise HTTPException(status_code=422, detail="Jumlah stok tidak valid.")
    if not 2 <= len(clean_category) <= 60:
        raise HTTPException(status_code=422, detail="Kategori harus 2–60 karakter.")
    return clean_name, description.strip(), price, stock, clean_category, validate_image_url(image_url)


@app.post("/api/admin/products", status_code=201)
async def create_product(
    request: Request,
    name: str = Form(...),
    description: str = Form(...),
    price: int = Form(..., ge=0, le=2_000_000_000),
    stock: int = Form(..., ge=0, le=1_000_000),
    category: str = Form(...),
    image_url: str = Form(""),
    image: UploadFile | None = File(None),
    admin: dict[str, Any] = Depends(require_admin),
):
    name, description, price, stock, category, image_url = product_values(
        name, description, price, stock, category, image_url
    )
    uploaded_url = await save_product_image(image)
    with get_db() as conn:
        cursor = conn.execute(
            """INSERT INTO store_products
               (name, description, price, stock, category, image_url, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (name, description, price, stock, category, uploaded_url or image_url, utc_now(), utc_now()),
        )
        product_id = cursor.lastrowid
    log_store_event("admin_product_created", username=admin["username"], ip=client_ip(request), product_id=product_id)
    return {"id": product_id, "message": "Produk berhasil ditambahkan."}


@app.put("/api/admin/products/{product_id}")
async def update_product(
    product_id: int,
    request: Request,
    name: str = Form(...),
    description: str = Form(...),
    price: int = Form(..., ge=0, le=2_000_000_000),
    stock: int = Form(..., ge=0, le=1_000_000),
    category: str = Form(...),
    image_url: str = Form(""),
    image: UploadFile | None = File(None),
    admin: dict[str, Any] = Depends(require_admin),
):
    name, description, price, stock, category, image_url = product_values(
        name, description, price, stock, category, image_url
    )
    uploaded_url = await save_product_image(image)
    with get_db() as conn:
        existing = conn.execute(
            "SELECT image_url FROM store_products WHERE id = ?", (product_id,)
        ).fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="Produk tidak ditemukan.")
        final_image = uploaded_url or image_url or existing["image_url"]
        conn.execute(
            """UPDATE store_products SET name = ?, description = ?, price = ?, stock = ?,
               category = ?, image_url = ?, updated_at = ? WHERE id = ?""",
            (name, description, price, stock, category, final_image, utc_now(), product_id),
        )
    log_store_event("admin_product_updated", username=admin["username"], ip=client_ip(request), product_id=product_id)
    return {"message": "Produk berhasil diperbarui."}


@app.delete("/api/admin/products/{product_id}")
def delete_product(product_id: int, request: Request, admin: dict[str, Any] = Depends(require_admin)):
    with get_db() as conn:
        cursor = conn.execute("UPDATE store_products SET active = 0, updated_at = ? WHERE id = ?", (utc_now(), product_id))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Produk tidak ditemukan.")
    log_store_event("admin_product_archived", username=admin["username"], ip=client_ip(request), product_id=product_id)
    return {"message": "Produk diarsipkan dari katalog."}


@app.get("/api/admin/dashboard")
def admin_dashboard(
    days: Literal["7", "30", "90"] = "30",
    admin: dict[str, Any] = Depends(require_admin),
):
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=int(days) - 1)
    end = today + timedelta(days=1)
    with get_db() as conn:
        rows = conn.execute(
            """SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS orders,
                      COUNT(CASE WHEN payment_status = 'paid' THEN 1 END) AS paid_orders,
                      SUM(CASE WHEN payment_status = 'paid' THEN subtotal ELSE 0 END) AS revenue
               FROM store_orders
               WHERE payment_is_demo = 0 AND created_at >= ? AND created_at < ?
               GROUP BY day""",
            (start.isoformat(), end.isoformat()),
        ).fetchall()
        pending_reviews = conn.execute(
            """SELECT COUNT(*) FROM store_orders
               WHERE status = 'under_review' AND payment_method = 'bank_transfer' AND payment_is_demo = 0"""
        ).fetchone()[0]
    daily = {row["day"]: row for row in rows}
    series = []
    for offset in range(int(days)):
        day = (start + timedelta(days=offset)).isoformat()
        row = daily.get(day)
        series.append({"date": day, "revenue": row["revenue"] if row else 0,
                       "paid_orders": row["paid_orders"] if row else 0})
    return {
        "from": start.isoformat(), "to": today.isoformat(), "currency": "IDR", "time_zone": "UTC",
        "totals": {key: sum(row[key] for row in rows) for key in ("revenue", "paid_orders", "orders")},
        "series": series, "pending_reviews": pending_reviews,
    }


@app.get("/api/admin/orders")
def admin_orders(
    status: str = Query(
        "",
        pattern=r"^(|awaiting_payment|awaiting_proof|under_review|paid|approved|packed|shipped|delivered|rejected|cancelled)$",
    ),
    admin: dict[str, Any] = Depends(require_admin),
):
    query = "SELECT id FROM store_orders"
    params: list[Any] = []
    if status:
        query += " WHERE status = ?"
        params.append(status)
    query += " ORDER BY created_at DESC"
    with get_db() as conn:
        rows = conn.execute(query, params).fetchall()
        items = [order_summary(conn, row["id"]) for row in rows]
        for item in items:
            proof = conn.execute(
                "SELECT file_name FROM store_payment_proofs WHERE id = (SELECT current_proof_id FROM store_orders WHERE id = ?)",
                (item["id"],),
            ).fetchone()
            item["has_proof"] = bool(proof and proof["file_name"])
    return {"items": items}


@app.post("/api/admin/orders/{order_id}/review")
def review_order(
    order_id: int,
    data: OrderDecision,
    request: Request,
    admin: dict[str, Any] = Depends(require_admin),
):
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        order = conn.execute(
            "SELECT current_proof_id, payment_method, status FROM store_orders WHERE id = ?", (order_id,)
        ).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")
        if (order["payment_method"] != "bank_transfer" or order["status"] != "under_review"
                or order["current_proof_id"] is None):
            raise HTTPException(status_code=409, detail="Pesanan belum memiliki bukti yang menunggu verifikasi.")
        decision = "approved" if data.decision == "approve" else "rejected"
        if decision == "rejected" and len(data.note.strip()) < 3:
            raise HTTPException(status_code=422, detail="Alasan penolakan harus diisi (minimal 3 karakter).")
        conn.execute(
            """UPDATE store_payment_proofs SET decision = ?, reviewed_by = ?, rejection_reason = ?
               WHERE id = ?""",
            (decision, admin["id"], data.note.strip() if decision == "rejected" else "", order["current_proof_id"]),
        )
        now = utc_now()
        conn.execute(
            """UPDATE store_orders
               SET status = ?, payment_status = CASE WHEN ? = 'approved' THEN 'paid' ELSE payment_status END,
                   updated_at = ?
               WHERE id = ?""",
            (decision, decision, now, order_id),
        )
        conn.execute(
            "INSERT INTO store_order_events (order_id, status, note, created_by, created_at) VALUES (?, ?, ?, ?, ?)",
            (order_id, decision, data.note.strip() or "Bukti pembayaran disetujui.", admin["id"], now),
        )
    log_store_event(
        f"admin_payment_{decision}",
        username=admin["username"],
        ip=client_ip(request),
        order_id=order_id,
        note=data.note.strip(),
    )
    return {"message": "Pembayaran disetujui." if decision == "approved" else "Pembayaran ditolak."}


@app.get("/api/admin/users")
def admin_users(admin: dict[str, Any] = Depends(require_admin)):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT id, full_name, username, email, role, active, created_at
               FROM store_users ORDER BY role DESC, created_at DESC"""
        ).fetchall()
    return {"items": [dict(row) for row in rows]}


@app.get("/api/admin/couriers")
def admin_couriers(admin: dict[str, Any] = Depends(require_admin)):
    with get_db() as conn:
        rows = conn.execute(
            """SELECT id, full_name, username, email, role, active, created_at
               FROM store_users
               WHERE role = 'courier'
               ORDER BY active DESC, full_name""",
        ).fetchall()
    return {"items": [dict(row) for row in rows]}


@app.patch("/api/admin/users/{user_id}/role")
def set_user_role(
    user_id: int,
    data: AccountRole,
    request: Request,
    admin: dict[str, Any] = Depends(require_admin),
):
    with get_db() as conn:
        target = conn.execute(
            "SELECT id, role, active FROM store_users WHERE id = ?", (user_id,)
        ).fetchone()
        if target is None:
            raise HTTPException(status_code=404, detail="Akun tidak ditemukan.")
        if user_id == admin["id"] and data.role != "admin":
            raise HTTPException(status_code=400, detail="Admin tidak dapat mengubah role akun sendiri.")
        if target["role"] == "admin" and data.role != "admin":
            remaining = conn.execute(
                "SELECT COUNT(*) FROM store_users WHERE role = 'admin' AND active = 1 AND id != ?",
                (user_id,),
            ).fetchone()[0]
            if remaining == 0:
                raise HTTPException(status_code=400, detail="Tidak dapat mengubah satu-satunya admin.")
        conn.execute("UPDATE store_users SET role = ? WHERE id = ?", (data.role, user_id))
    log_store_event(
        "admin_user_role_changed",
        username=admin["username"],
        ip=client_ip(request),
        target_user_id=user_id,
        role=data.role,
    )
    return {"message": "Role akun diperbarui."}


@app.patch("/api/admin/users/{user_id}")
def set_user_status(
    user_id: int,
    data: AccountStatus,
    request: Request,
    admin: dict[str, Any] = Depends(require_admin),
):
    with get_db() as conn:
        target = conn.execute("SELECT id, role, active FROM store_users WHERE id = ?", (user_id,)).fetchone()
        if target is None:
            raise HTTPException(status_code=404, detail="Akun tidak ditemukan.")
        if user_id == admin["id"] and not data.active:
            raise HTTPException(status_code=400, detail="Admin tidak dapat menonaktifkan akunnya sendiri.")
        if target["role"] == "admin" and target["active"] and not data.active:
            remaining = conn.execute(
                "SELECT COUNT(*) FROM store_users WHERE role = 'admin' AND active = 1 AND id != ?", (user_id,)
            ).fetchone()[0]
            if remaining == 0:
                raise HTTPException(status_code=400, detail="Tidak dapat menonaktifkan satu-satunya admin.")
        conn.execute("UPDATE store_users SET active = ? WHERE id = ?", (int(data.active), user_id))
        if not data.active:
            conn.execute(
                "UPDATE store_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (utc_now(), user_id),
            )
    log_store_event(
        "admin_user_status_changed",
        username=admin["username"],
        ip=client_ip(request),
        target_user_id=user_id,
        active=data.active,
    )
    return {"message": "Status akun diperbarui."}


def report_rows(from_date: date, to_date: date) -> list[dict[str, Any]]:
    if to_date < from_date:
        raise HTTPException(status_code=422, detail="Tanggal akhir tidak boleh sebelum tanggal awal.")
    start = datetime.combine(from_date, time.min, tzinfo=timezone.utc).isoformat()
    end = datetime.combine(to_date + timedelta(days=1), time.min, tzinfo=timezone.utc).isoformat()
    with get_db() as conn:
        rows = conn.execute(
            """SELECT o.order_number, o.created_at, u.username, o.recipient_name, o.phone,
                      o.subtotal, o.status, o.payment_is_demo,
                      GROUP_CONCAT(i.product_name || ' × ' || i.quantity, '; ') AS items
               FROM store_orders o JOIN store_users u ON u.id = o.user_id
               LEFT JOIN store_order_items i ON i.order_id = o.id
               WHERE o.created_at >= ? AND o.created_at < ?
               GROUP BY o.id ORDER BY o.created_at DESC""",
            (start, end),
        ).fetchall()
    result = [dict(row) for row in rows]
    for row in result:
        if row["payment_is_demo"]:
            row["status"] = f'DEMO: {row["status"]}'
    return result


@app.get("/api/admin/reports")
def export_report(
    from_date: date = Query(..., alias="from"),
    to_date: date = Query(..., alias="to"),
    format: str = Query("xlsx", pattern=r"^(xlsx|pdf)$"),
    admin: dict[str, Any] = Depends(require_admin),
):
    rows = report_rows(from_date, to_date)
    filename = f"srs-penjualan-{from_date.isoformat()}-{to_date.isoformat()}"
    if format == "xlsx":
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Laporan Transaksi"
        sheet.append(["Nomor Pesanan", "Waktu (UTC)", "Username", "Penerima", "Telepon", "Produk", "Total (Rp)", "Status"])
        for row in rows:
            sheet.append([
                row["order_number"], row["created_at"], row["username"], row["recipient_name"],
                row["phone"], row["items"] or "", row["subtotal"], row["status"],
            ])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for column, width in {"A": 25, "B": 29, "C": 20, "D": 25, "E": 18, "F": 55, "G": 18, "H": 20}.items():
            sheet.column_dimensions[column].width = width
        stream = io.BytesIO()
        workbook.save(stream)
        stream.seek(0)
        return StreamingResponse(
            stream,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}.xlsx"'},
        )

    stream = io.BytesIO()
    document = SimpleDocTemplate(stream, pagesize=landscape(A4), title="Laporan Transaksi SRS STORE")
    styles = getSampleStyleSheet()
    content = [
        Paragraph("SRS STORE · Laporan Transaksi", styles["Title"]),
        Paragraph(f"Periode {from_date.isoformat()} sampai {to_date.isoformat()} (UTC)", styles["Normal"]),
        Spacer(1, 14),
    ]
    table_data = [["Pesanan", "Tanggal", "Customer", "Penerima", "Produk", "Total (Rp)", "Status"]]
    for row in rows:
        table_data.append([
            row["order_number"], row["created_at"][:16], row["username"], row["recipient_name"],
            Paragraph((row["items"] or "").replace("&", "&amp;").replace("<", "&lt;"), styles["BodyText"]),
            f'{row["subtotal"]:,}'.replace(",", "."), row["status"],
        ])
    table = Table(table_data, repeatRows=1, colWidths=[95, 90, 75, 90, 195, 75, 105])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1d3328")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cfd8cf")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f5ef")]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    content.append(table)
    document.build(content)
    stream.seek(0)
    return StreamingResponse(
        stream,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}.pdf"'},
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("store.main:app", host="127.0.0.1", port=8001, reload=True)
