"""SRS STORE e-commerce application, kept separate from the SIEM console."""

import io
import json
import logging
import os
import re
import secrets
import sqlite3
import uuid
from contextlib import contextmanager, asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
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


class RegisterInput(BaseModel):
    full_name: str = Field(min_length=2, max_length=80)
    username: str = Field(min_length=3, max_length=30, pattern=r"^[a-zA-Z0-9_]+$")
    email: str = Field(min_length=5, max_length=120)
    password: str = Field(min_length=8, max_length=128)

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
        return normalized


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
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS store_users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                username TEXT NOT NULL UNIQUE,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'customer' CHECK (role IN ('customer', 'admin')),
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS store_sessions (
                session_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES store_users(id) ON DELETE CASCADE,
                expires_at TEXT NOT NULL,
                revoked_at TEXT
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
                recipient_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                address TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                subtotal INTEGER NOT NULL CHECK (subtotal >= 0),
                status TEXT NOT NULL CHECK (status IN ('awaiting_proof', 'under_review', 'approved', 'rejected')),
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
            CREATE INDEX IF NOT EXISTS idx_store_orders_user ON store_orders(user_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_store_orders_status ON store_orders(status, created_at);
            CREATE INDEX IF NOT EXISTS idx_store_order_items_order ON store_order_items(order_id);
        """)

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


def make_session(user: dict[str, Any]) -> dict[str, str]:
    session_id = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_DAYS)
    with get_db() as conn:
        conn.execute(
            "INSERT INTO store_sessions (session_id, user_id, expires_at) VALUES (?, ?, ?)",
            (session_id, user["id"], expires.isoformat()),
        )
    return {
        "access_token": issue_token(user["id"], user["role"], session_id, "access", timedelta(minutes=ACCESS_TOKEN_MINUTES)),
        "refresh_token": issue_token(user["id"], user["role"], session_id, "refresh", timedelta(days=REFRESH_TOKEN_DAYS)),
        "token_type": "bearer",
    }


def decode_token(token: str, expected_type: str) -> dict[str, Any]:
    try:
        claims = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
    except JWTError as exc:
        raise HTTPException(status_code=401, detail="Sesi tidak valid atau telah kedaluwarsa.") from exc
    if claims.get("type") != expected_type or not claims.get("sid"):
        raise HTTPException(status_code=401, detail="Jenis token tidak sesuai.")
    return claims


def bearer_token(request: Request) -> str:
    scheme, separator, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not separator or not token.strip():
        raise HTTPException(status_code=401, detail="Silakan masuk terlebih dahulu.")
    return token.strip()


def get_current_user(request: Request) -> dict[str, Any]:
    claims = decode_token(bearer_token(request), "access")
    with get_db() as conn:
        row = conn.execute(
            """SELECT u.id, u.full_name, u.username, u.email, u.role, u.active
               FROM store_users u JOIN store_sessions s ON s.user_id = u.id
               WHERE u.id = ? AND s.session_id = ? AND s.revoked_at IS NULL
                 AND s.expires_at > ?""",
            (claims.get("sub"), claims["sid"], utc_now()),
        ).fetchone()
    if row is None or not row["active"]:
        raise HTTPException(status_code=401, detail="Akun tidak aktif atau sesi sudah berakhir.")
    return dict(row)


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
                  (SELECT file_name FROM store_payment_proofs WHERE id = o.current_proof_id) AS proof_file,
                  (SELECT decision FROM store_payment_proofs WHERE id = o.current_proof_id) AS proof_decision,
                  (SELECT rejection_reason FROM store_payment_proofs WHERE id = o.current_proof_id) AS rejection_reason
           FROM store_orders o JOIN store_users u ON u.id = o.user_id WHERE o.id = ?""",
        (order_id,),
    ).fetchone()
    if order is None:
        raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")
    result = dict(order)
    result["items"] = [
        dict(row) for row in conn.execute(
            "SELECT product_id, product_name, unit_price, quantity, line_total FROM store_order_items WHERE order_id = ?",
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


@app.get("/")
def home():
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "srs-store"}


@app.post("/api/auth/register", status_code=201)
def register(data: RegisterInput, request: Request):
    try:
        with get_db() as conn:
            cursor = conn.execute(
                """INSERT INTO store_users (full_name, username, email, password_hash, role, created_at)
                   VALUES (?, ?, ?, ?, 'customer', ?)""",
                (data.full_name, data.username, data.email, PASSWORDS.hash(data.password), utc_now()),
            )
            user_id = cursor.lastrowid
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Username atau email sudah terdaftar.") from exc
    log_store_event("register_success", username=data.username, ip=client_ip(request))
    return {"message": "Akun berhasil dibuat.", "user_id": user_id}


@app.post("/api/auth/login")
def login(data: LoginInput, request: Request):
    with get_db() as conn:
        user = conn.execute(
            "SELECT id, full_name, username, email, password_hash, role, active FROM store_users WHERE username = ?",
            (data.username.strip(),),
        ).fetchone()
    if user is None or not user["active"] or not PASSWORDS.verify(data.password, user["password_hash"]):
        log_store_event("login_failed", username=data.username.strip(), ip=client_ip(request))
        raise HTTPException(status_code=401, detail="Username atau password salah.")
    user_data = {key: user[key] for key in ("id", "full_name", "username", "email", "role")}
    session = make_session(user_data)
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
            """SELECT u.id, u.full_name, u.username, u.email, u.role, u.active
               FROM store_users u JOIN store_sessions s ON s.user_id = u.id
               WHERE u.id = ? AND s.session_id = ? AND s.revoked_at IS NULL
                 AND s.expires_at > ?""",
            (claims.get("sub"), claims["sid"], utc_now()),
        ).fetchone()
    if row is None or not row["active"]:
        raise HTTPException(status_code=401, detail="Sesi sudah berakhir.")
    user = dict(row)
    return {"access_token": issue_access(user, claims["sid"]), "token_type": "bearer"}


@app.get("/api/auth/me")
def me(user: dict[str, Any] = Depends(get_current_user)):
    return {key: user[key] for key in ("id", "full_name", "username", "email", "role")}


@app.post("/api/auth/logout")
def logout(request: Request, user: dict[str, Any] = Depends(get_current_user)):
    claims = decode_token(bearer_token(request), "access")
    with get_db() as conn:
        conn.execute(
            "UPDATE store_sessions SET revoked_at = ? WHERE session_id = ? AND user_id = ?",
            (utc_now(), claims["sid"], user["id"]),
        )
    log_store_event("logout", username=user["username"], ip=client_ip(request))
    return {"message": "Anda sudah keluar."}


@app.get("/api/products")
def list_products(
    search: str = Query("", max_length=100),
    category: str = Query("", max_length=60),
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
               WHERE o.user_id = ? AND i.product_id = ? AND o.status = 'approved' LIMIT 1""",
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
               (order_number, user_id, recipient_name, phone, address, notes, subtotal, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'awaiting_proof', ?, ?)""",
            (order_number, user["id"], data.recipient_name.strip(), data.phone, data.address.strip(),
             data.notes.strip(), subtotal, now, now),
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
            order = conn.execute(
                "SELECT status FROM store_orders WHERE id = ? AND user_id = ?", (order_id, user["id"])
            ).fetchone()
            if order is None:
                raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")
            if order["status"] not in ("awaiting_proof", "rejected"):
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


@app.get("/api/admin/orders")
def admin_orders(
    status: str = Query("", pattern=r"^(|awaiting_proof|under_review|approved|rejected)$"),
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
        order = conn.execute(
            "SELECT current_proof_id, status FROM store_orders WHERE id = ?", (order_id,)
        ).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")
        if order["status"] != "under_review" or order["current_proof_id"] is None:
            raise HTTPException(status_code=409, detail="Pesanan belum memiliki bukti yang menunggu verifikasi.")
        decision = "approved" if data.decision == "approve" else "rejected"
        if decision == "rejected" and len(data.note.strip()) < 3:
            raise HTTPException(status_code=422, detail="Alasan penolakan harus diisi (minimal 3 karakter).")
        conn.execute(
            """UPDATE store_payment_proofs SET decision = ?, reviewed_by = ?, rejection_reason = ?
               WHERE id = ?""",
            (decision, admin["id"], data.note.strip() if decision == "rejected" else "", order["current_proof_id"]),
        )
        conn.execute(
            "UPDATE store_orders SET status = ?, updated_at = ? WHERE id = ?",
            (decision, utc_now(), order_id),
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
                      o.subtotal, o.status, GROUP_CONCAT(i.product_name || ' × ' || i.quantity, '; ') AS items
               FROM store_orders o JOIN store_users u ON u.id = o.user_id
               LEFT JOIN store_order_items i ON i.order_id = o.id
               WHERE o.created_at >= ? AND o.created_at < ?
               GROUP BY o.id ORDER BY o.created_at DESC""",
            (start, end),
        ).fetchall()
    return [dict(row) for row in rows]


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
    table = Table(table_data, repeatRows=1, colWidths=[95, 90, 75, 90, 220, 75, 80])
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
