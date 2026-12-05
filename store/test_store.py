import io
import logging
import os
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from pathlib import Path

os.environ["JWT_SECRET"] = "store-test-signing-secret-that-is-long-enough-123456"
os.environ["INITIAL_ADMIN_USERNAME"] = "store_admin_test"
os.environ["INITIAL_ADMIN_PASSWORD"] = "StoreAdminPass123!"
os.environ["INITIAL_ADMIN_EMAIL"] = "store-admin@example.test"
_TEST_DATA = tempfile.TemporaryDirectory(prefix="srs-store-tests-")
os.environ["STORE_DATA_DIR"] = _TEST_DATA.name

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from store import main as shop


def tearDownModule():
    for handler in list(shop.store_logger.handlers):
        handler.close()
        shop.store_logger.removeHandler(handler)
    _TEST_DATA.cleanup()


class StoreApiTests(unittest.TestCase):
    def setUp(self):
        sender = patch.object(shop, "send_verification_email")
        self.mock_email = sender.start()
        self.addCleanup(sender.stop)
        demo_env = patch.dict(os.environ, {"STORE_DEMO_PAYMENTS": "true"})
        demo_env.start()
        self.addCleanup(demo_env.stop)
        self.temp = tempfile.TemporaryDirectory(prefix="srs-store-test-")
        root = Path(self.temp.name)
        shop.STORE_DATA_DIR = root
        shop.STORE_DB_PATH = root / "store.db"
        shop.PRODUCT_MEDIA_DIR = root / "media" / "products"
        shop.PROOF_MEDIA_DIR = root / "private" / "payment-proofs"
        shop.PRODUCT_MEDIA_DIR.mkdir(parents=True)
        shop.PROOF_MEDIA_DIR.mkdir(parents=True)
        # Other test modules may have detached the shared file handler, so capture
        # this module's events in its own log file.
        self.log_path = root / "store-security.log"
        handler = logging.FileHandler(self.log_path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(message)s"))
        shop.store_logger.addHandler(handler)
        shop.store_logger.setLevel(logging.INFO)
        self.addCleanup(handler.close)
        self.addCleanup(shop.store_logger.removeHandler, handler)
        self.client = TestClient(shop.app)
        self.client.__enter__()
        response = self.client.post(
            "/api/auth/login",
            json={"username": "store_admin_test", "password": "StoreAdminPass123!"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.admin_headers = {"Authorization": f"Bearer {response.json()['access_token']}"}

    def tearDown(self):
        self.client.__exit__(None, None, None)
        # Windows keeps the log file locked while a handler holds it open.
        for handler in list(shop.store_logger.handlers):
            handler.close()
            shop.store_logger.removeHandler(handler)
        self.temp.cleanup()

    def read_security_log(self):
        return self.log_path.read_text(encoding="utf-8") if self.log_path.exists() else ""

    def create_customer(self, suffix="1"):
        username = f"customer{suffix}"
        sent = self.client.post("/api/auth/email-code", json={"email": f"{username}@example.test"})
        self.assertEqual(sent.status_code, 200, sent.text)
        code = self.mock_email.call_args.args[1]
        response = self.client.post(
            "/api/auth/register",
            json={
                "full_name": f"Customer Test {suffix}",
                "username": username,
                "email": f"{username}@example.test",
                "email_code": code,
                "password": "CustomerPass123!",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        login = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": "CustomerPass123!"},
        )
        self.assertEqual(login.status_code, 200, login.text)
        return login.json(), username

    def test_store_api_responses_are_not_cached_or_framed(self):
        for response in (
            self.client.get("/api/auth/me", headers=self.admin_headers),
            self.client.get("/api/admin/users", headers=self.admin_headers),
            self.client.get("/api/admin/users"),
        ):
            self.assertEqual(response.headers.get("cache-control"), "no-store")
            self.assertEqual(response.headers.get("x-content-type-options"), "nosniff")
        home = self.client.get("/")
        self.assertEqual(home.headers.get("x-frame-options"), "DENY")
        self.assertEqual(home.headers.get("referrer-policy"), "no-referrer")

    def test_admin_dashboard_counts_paid_non_demo_by_order_creation_day(self):
        customer, _ = self.create_customer()
        customer_headers = {"Authorization": f"Bearer {customer['access_token']}"}
        endpoint = "/api/admin/dashboard?days=7"
        self.assertEqual(self.client.get(endpoint).status_code, 401)
        self.assertEqual(self.client.get(endpoint, headers=customer_headers).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/dashboard?days=8", headers=self.admin_headers).status_code, 422)
        today = datetime.now(timezone.utc).date().isoformat()
        with shop.get_db() as conn:
            conn.executemany(
                """INSERT INTO store_orders (order_number, user_id, recipient_name, phone, address,
                   subtotal, payment_method, payment_is_demo, payment_status, status, created_at, updated_at)
                   VALUES (?, ?, 'Private recipient', 'Private phone', 'Private address', ?, ?, ?, ?, ?, ?, ?)""",
                [(number, customer["user"]["id"], total, method, demo, payment, status,
                  f"{day}T12:00:00+00:00", f"{today}T13:00:00+00:00")
                 for number, total, method, demo, payment, status, day in [
                     ("PAID", 25000, "cod", 0, "paid", "delivered", today),
                     ("UNPAID", 30000, "cod", 0, "pending", "approved", today),
                     ("DEMO", 40000, "qris", 1, "paid", "approved", today),
                     ("OLD-PROOF", 50000, "bank_transfer", 0, "pending", "under_review", "2000-01-01"),
                     ("OLD-PAID", 60000, "bank_transfer", 0, "paid", "delivered", "2000-01-01"),
                 ]],
            )
        response = self.client.get(endpoint, headers=self.admin_headers)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["currency"], "IDR")
        self.assertEqual(data["time_zone"], "UTC")
        self.assertEqual(len(data["series"]), 7)
        self.assertEqual(data["series"][-1], {"date": today, "revenue": 25000, "paid_orders": 1})
        self.assertTrue(all(point["revenue"] == 0 for point in data["series"][:-1]))
        self.assertEqual(data["totals"], {"revenue": 25000, "paid_orders": 1, "orders": 2})
        self.assertEqual(data["pending_reviews"], 1)
        self.assertNotIn("Private", response.text)
        self.assertNotIn("PAID", response.text)

    def test_registration_login_logout_and_role_guard(self):
        session, username = self.create_customer()
        headers = {"Authorization": f"Bearer {session['access_token']}"}
        self.assertEqual(session["user"]["role"], "customer")
        denied = self.client.get("/api/admin/users", headers=headers)
        self.assertEqual(denied.status_code, 403)

        failed_login = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": "incorrect-password"},
        )
        self.assertEqual(failed_login.status_code, 401)

        logout = self.client.post("/api/auth/logout", headers=headers)
        self.assertEqual(logout.status_code, 200)
        revoked = self.client.get("/api/auth/me", headers=headers)
        self.assertEqual(revoked.status_code, 401)

    def test_logout_with_refresh_revokes_only_that_session(self):
        session, username = self.create_customer()
        second = self.client.post(
            "/api/auth/login", json={"username": username, "password": "CustomerPass123!"}
        ).json()
        access = {"Authorization": f"Bearer {session['access_token']}"}
        refresh = {"Authorization": f"Bearer {session['refresh_token']}"}
        other = {"Authorization": f"Bearer {second['access_token']}"}
        self.assertEqual(self.client.get("/api/auth/me", headers=refresh).status_code, 401)
        self.assertEqual(self.client.post("/api/auth/logout", headers=refresh).status_code, 200)
        self.assertEqual(self.client.post("/api/auth/logout", headers=refresh).status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me", headers=access).status_code, 401)
        self.assertEqual(self.client.post("/api/auth/refresh", headers=refresh).status_code, 401)
        self.assertEqual(self.client.get("/api/auth/me", headers=other).status_code, 200)

    def test_checkout_private_proof_approval_review_and_exports(self):
        customer, _ = self.create_customer()
        customer_headers = {"Authorization": f"Bearer {customer['access_token']}"}

        products = self.client.get("/api/products").json()["items"]
        product = products[0]
        # Seed a pre-existing transfer order: new checkout must never create one.
        with shop.get_db() as conn:
            now = shop.utc_now()
            order_id = conn.execute(
                """INSERT INTO store_orders (order_number, user_id, recipient_name, phone, address,
                   subtotal, payment_method, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, 'bank_transfer', 'awaiting_proof', ?, ?)""",
                ("LEGACY-XFER", customer["user"]["id"], "Customer Test", "081234567890",
                 "Jalan Contoh Nomor 12, Kota Bandung", product["price"] * 2, now, now),
            ).lastrowid
            conn.execute(
                """INSERT INTO store_order_items (order_id, product_id, product_name, unit_price, quantity, line_total)
                   VALUES (?, ?, ?, ?, 2, ?)""",
                (order_id, product["id"], product["name"], product["price"], product["price"] * 2),
            )
        order = self.client.get(f"/api/orders/{order_id}", headers=customer_headers).json()
        self.assertEqual(order["status"], "awaiting_proof")
        self.assertEqual(order["items"][0]["quantity"], 2)
        denied = self.client.post(f"/api/orders/{order_id}/pay", headers=customer_headers, json={"paid": True})
        self.assertEqual(denied.status_code, 409, denied.text)

        before_approval = self.client.post(
            f"/api/products/{product['id']}/reviews",
            headers=customer_headers,
            json={"rating": 5, "comment": "Produk bagus dan sesuai."},
        )
        self.assertEqual(before_approval.status_code, 403)

        proof = self.client.post(
            f"/api/orders/{order['id']}/proof",
            headers=customer_headers,
            files={"file": ("transfer.pdf", b"%PDF-1.4\nSRS test receipt\n", "application/pdf")},
        )
        self.assertEqual(proof.status_code, 201, proof.text)
        current_order = self.client.get(
            f"/api/orders/{order['id']}", headers=customer_headers
        ).json()
        self.assertEqual(current_order["status"], "under_review")
        private_proof = self.client.get(
            f"/api/orders/{order['id']}/proof", headers=customer_headers
        )
        self.assertEqual(private_proof.status_code, 200)
        self.assertTrue(private_proof.content.startswith(b"%PDF-"))

        other_customer, _ = self.create_customer("2")
        other_proof = self.client.get(
            f"/api/orders/{order['id']}/proof",
            headers={"Authorization": f"Bearer {other_customer['access_token']}"},
        )
        self.assertEqual(other_proof.status_code, 404)

        admin_orders = self.client.get("/api/admin/orders", headers=self.admin_headers)
        self.assertEqual(admin_orders.status_code, 200, admin_orders.text)
        self.assertTrue(admin_orders.json()["items"][0]["has_proof"])
        approval = self.client.post(
            f"/api/admin/orders/{order['id']}/review",
            headers=self.admin_headers,
            json={"decision": "approve", "note": ""},
        )
        self.assertEqual(approval.status_code, 200, approval.text)
        reviewed_order = self.client.get(
            f"/api/orders/{order['id']}", headers=customer_headers
        ).json()
        self.assertEqual(reviewed_order["payment_status"], "paid")
        self.assertTrue(any(event["status"] == "approved" for event in reviewed_order["events"]))

        reviewed = self.client.post(
            f"/api/products/{product['id']}/reviews",
            headers=customer_headers,
            json={"rating": 5, "comment": "Produk bagus dan sesuai."},
        )
        self.assertEqual(reviewed.status_code, 201, reviewed.text)
        details = self.client.get(f"/api/products/{product['id']}")
        self.assertEqual(details.json()["review_count"], 1)

        today = datetime.now(timezone.utc).date().isoformat()
        workbook = self.client.get(
            f"/api/admin/reports?from={today}&to={today}&format=xlsx",
            headers=self.admin_headers,
        )
        self.assertEqual(workbook.status_code, 200, workbook.text)
        self.assertTrue(workbook.content.startswith(b"PK"))
        pdf = self.client.get(
            f"/api/admin/reports?from={today}&to={today}&format=pdf",
            headers=self.admin_headers,
        )
        self.assertEqual(pdf.status_code, 200, pdf.text)
        self.assertTrue(pdf.content.startswith(b"%PDF-"))

    def test_registration_password_lock_tracking_and_roles(self):
        weak = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Weak Password Test",
                "username": "weak_password",
                "email": "weak.password@example.test",
                "password": "password123",
            },
        )
        self.assertEqual(weak.status_code, 422)

        session, username = self.create_customer("lock")
        for attempt in range(5):
            login = self.client.post(
                "/api/auth/login",
                json={"username": username, "password": "wrong-password"},
            )
            self.assertIn(login.status_code, (401, 423))
        locked = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": "CustomerPass123!"},
        )
        self.assertEqual(locked.status_code, 423)

        self.client.post("/api/auth/email-code", json={"email": "courier.test@example.test"})
        courier = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Courier Test",
                "username": "courier_test",
                "email": "courier.test@example.test",
                "email_code": self.mock_email.call_args.args[1],
                "password": "CourierPass123!",
            },
        )
        self.assertEqual(courier.status_code, 201)

    def test_email_verification_expiry_attempts_and_resend(self):
        values = {"full_name": "Email Test", "username": "emailtest",
                  "email": "emailtest@example.test", "password": "CustomerPass123!", "email_code": "000000"}
        self.assertEqual(self.client.post("/api/auth/register", json=values).status_code, 422)
        self.assertEqual(self.client.post("/api/auth/email-code", json={"email": values["email"]}).status_code, 200)
        correct = self.mock_email.call_args.args[1]
        self.assertEqual(self.client.post("/api/auth/email-code", json={"email": values["email"]}).status_code, 429)
        values["email_code"] = "111111" if correct != "111111" else "222222"
        for _ in range(5):
            self.assertEqual(self.client.post("/api/auth/register", json=values).status_code, 422)
        values["email_code"] = correct
        self.assertEqual(self.client.post("/api/auth/register", json=values).status_code, 422)
        with shop.get_db() as conn:
            conn.execute("UPDATE store_email_codes SET attempts = 0, expires_at = '2000-01-01' WHERE email = ?", (values["email"],))
        self.assertEqual(self.client.post("/api/auth/register", json=values).status_code, 422)

    def test_payment_methods_fail_closed_by_default(self):
        customer, _ = self.create_customer("securepay")
        headers = {"Authorization": f"Bearer {customer['access_token']}"}
        product = self.client.get("/api/products").json()["items"][0]
        self.client.put(f"/api/cart/items/{product['id']}", headers=headers, json={"quantity": 1})
        payload = {"recipient_name": "Customer Test", "phone": "081234567890",
                   "address": "Jalan Contoh Nomor 12, Kota Bandung"}
        with patch.dict(os.environ):
            os.environ.pop("STORE_DEMO_PAYMENTS", None)
            methods = self.client.get("/api/payment-methods")
            self.assertEqual(methods.status_code, 200, methods.text)
            self.assertEqual(methods.json(), [
                {"id": "qris", "enabled": False}, {"id": "card", "enabled": False},
                {"id": "retail", "enabled": False}, {"id": "cod", "enabled": True},
            ])
            for method in ("qris", "card", "retail", "bank_transfer", "e_wallet", "virtual_account"):
                with self.subTest(method=method):
                    response = self.client.post("/api/checkout", headers=headers, json={**payload, "payment_method": method})
                    self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(self.client.get("/api/cart", headers=headers).json()["items"][0]["quantity"], 1)
            self.assertEqual(self.client.get(f"/api/products/{product['id']}").json()["stock"], product["stock"])
            self.assertEqual(self.client.get("/api/orders", headers=headers).json()["items"], [])
            order = self.client.post("/api/checkout", headers=headers, json=payload)
            self.assertEqual(order.status_code, 201, order.text)
            self.assertEqual(order.json()["payment_method"], "cod")
            self.assertEqual(order.json()["payment_status"], "pending")

    def test_digital_payment_reduces_stock_and_tracks_order(self):
        customer, _ = self.create_customer("payment")
        headers = {"Authorization": f"Bearer {customer['access_token']}"}
        product = self.client.get("/api/products").json()["items"][0]
        stock_before = product["stock"]

        self.client.put(
            f"/api/cart/items/{product['id']}",
            headers=headers,
            json={"quantity": 2},
        )
        order = self.client.post(
            "/api/checkout",
            headers=headers,
            json={
                "recipient_name": "Customer Payment",
                "phone": "081234567890",
                "address": "Jalan Pembayaran Nomor 20",
                "notes": "",
                "payment_method": "qris",
                "subtotal": 1,
                "payment_status": "paid",
            },
        )
        self.assertEqual(order.status_code, 201, order.text)
        order_data = order.json()
        self.assertEqual(order_data["status"], "awaiting_payment")
        self.assertEqual(order_data["payment_status"], "pending")
        self.assertIs(order_data["payment_is_demo"], True)
        self.assertEqual(order_data["subtotal"], product["price"] * 2)
        self.assertEqual(order_data["items"][0]["line_total"], product["price"] * 2)

        order_path = f"/api/orders/{order_data['id']}"
        proof = self.client.post(f"{order_path}/proof", headers=headers,
                                 files={"file": ("receipt.pdf", b"%PDF-test", "application/pdf")})
        self.assertEqual(proof.status_code, 409, proof.text)
        approval = self.client.post(f"/api/admin/orders/{order_data['id']}/review", headers=self.admin_headers,
                                    json={"decision": "approve"})
        self.assertEqual(approval.status_code, 409, approval.text)
        self.assertEqual(self.client.post(f"{order_path}/pay", headers=headers, json={}).status_code, 422)
        other, _ = self.create_customer("otherpayer")
        other_headers = {"Authorization": f"Bearer {other['access_token']}"}
        self.assertEqual(self.client.post(f"{order_path}/pay", headers=other_headers,
                                          json={"paid": True}).status_code, 404)
        with patch.dict(os.environ, {"STORE_DEMO_PAYMENTS": "false"}):
            self.assertEqual(self.client.post(f"{order_path}/pay", headers=headers,
                                              json={"paid": True}).status_code, 403)
        self.assertEqual(self.client.get(order_path, headers=headers).json()["payment_status"], "pending")
        premature_pack = self.client.patch(f"{order_path}/tracking", headers=self.admin_headers, json={"status": "packed"})
        self.assertEqual(premature_pack.status_code, 409, premature_pack.text)

        stock_after = self.client.get(f"/api/products/{product['id']}").json()["stock"]
        self.assertEqual(stock_after, stock_before - 2)

        paid = self.client.post(
            f"/api/orders/{order_data['id']}/pay",
            headers=headers,
            json={"paid": True},
        )
        self.assertEqual(paid.status_code, 200, paid.text)
        self.assertEqual(paid.json()["payment_status"], "paid")
        self.assertEqual(paid.json()["status"], "approved")
        self.assertEqual(paid.json()["subtotal"], order_data["subtotal"])
        self.assertIs(paid.json()["payment_is_demo"], True)
        today = datetime.now(timezone.utc).date()
        report = self.client.get(f"/api/admin/reports?from={today}&to={today}&format=xlsx", headers=self.admin_headers)
        self.assertEqual(report.status_code, 200, report.text)
        workbook = load_workbook(io.BytesIO(report.content), read_only=True)
        try:
            row = next(workbook.active.values)
            status_column = row.index("Status")
            _, order_row = workbook.active.values
            self.assertIn("DEMO", order_row[status_column])
        finally:
            workbook.close()
        replay = self.client.post(f"{order_path}/pay", headers=headers, json={"paid": True})
        self.assertEqual(replay.status_code, 200, replay.text)
        events = [event for event in replay.json()["events"] if event["status"] == "paid"]
        self.assertEqual(len(events), 1)
        self.assertIn("demo", events[0]["note"].lower())

    def test_payment_upgrade_preserves_legacy_orders_and_enables_card_checkout(self):
        customer, _ = self.create_customer("migration")
        headers = {"Authorization": f"Bearer {customer['access_token']}"}
        product = self.client.get("/api/products").json()["items"][0]
        buyer_id = customer["user"]["id"]
        now = shop.utc_now()
        with shop.get_db() as conn:
            conn.executescript("""
                DROP TABLE store_orders;
                CREATE TABLE store_orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_number TEXT NOT NULL UNIQUE,
                    user_id INTEGER NOT NULL REFERENCES store_users(id),
                    seller_id INTEGER REFERENCES store_users(id),
                    courier_id INTEGER REFERENCES store_users(id),
                    recipient_name TEXT NOT NULL, phone TEXT NOT NULL, address TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '', subtotal INTEGER NOT NULL,
                    payment_method TEXT NOT NULL DEFAULT 'bank_transfer'
                        CHECK (payment_method IN ('bank_transfer', 'virtual_account', 'e_wallet', 'cod')),
                    payment_status TEXT NOT NULL DEFAULT 'pending',
                    status TEXT NOT NULL, tracking_number TEXT NOT NULL DEFAULT '',
                    current_proof_id INTEGER, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
            """)
            for number, method, payment, status in (
                ("LEGACY-BANK", "bank_transfer", "pending", "approved"),
                ("LEGACY-DEMO", "e_wallet", "paid", "shipped"),
            ):
                conn.execute("""INSERT INTO store_orders (order_number, payment_method, payment_status,
                                    status, user_id, recipient_name, phone, address, subtotal, created_at, updated_at)
                                VALUES (?, ?, ?, ?, ?, 'Buyer', '081234567890', 'Jalan Contoh Nomor 12', 5000, ?, ?)""",
                             (number, method, payment, status, buyer_id, now, now))
            proof = conn.execute("""INSERT INTO store_payment_proofs (order_id, file_name, uploaded_at, decision)
                                   VALUES (1, 'historical.pdf', ?, 'approved')""", (now,)).lastrowid
            conn.execute("UPDATE store_orders SET current_proof_id = ? WHERE id = 1", (proof,))
            conn.execute("UPDATE store_orders SET tracking_number = 'EXISTING-RESI' WHERE id = 2")
            conn.execute("""INSERT INTO store_order_events (order_id, status, note, created_at)
                            VALUES (2, 'shipped', 'Existing event', ?)""", (now,))

        shop.init_db()
        shop.init_db()
        transfer = self.client.get("/api/orders/1", headers=headers).json()
        self.assertEqual(transfer["status"], "approved")
        self.assertEqual(transfer["payment_status"], "paid")
        self.assertEqual(transfer["current_proof_id"], proof)
        self.assertIs(transfer["payment_is_demo"], False)
        shipped = self.client.get("/api/orders/2", headers=headers).json()
        self.assertEqual(shipped["status"], "shipped")
        self.assertEqual(shipped["tracking_number"], "EXISTING-RESI")
        self.assertEqual(shipped["events"][0]["note"], "Existing event")
        self.assertIs(shipped["payment_is_demo"], True)
        with shop.get_db() as conn:
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.client.get("/api/payment-methods").json(), [
            {"id": "qris", "enabled": True}, {"id": "card", "enabled": True},
            {"id": "retail", "enabled": True}, {"id": "cod", "enabled": True},
        ])
        self.client.put(f"/api/cart/items/{product['id']}", headers=headers, json={"quantity": 1})
        order = self.client.post("/api/checkout", headers=headers, json={
            "payment_method": "card", "recipient_name": "Customer Test", "phone": "081234567890",
            "address": "Jalan Contoh Nomor 12, Kota Bandung",
        })
        self.assertEqual(order.status_code, 201, order.text)
        self.assertEqual(order.json()["payment_status"], "pending")
        self.assertIs(order.json()["payment_is_demo"], True)

    def test_role_assignment_chat_and_order_tracking(self):
        buyer, _ = self.create_customer("buyer")
        seller, _ = self.create_customer("seller")
        courier, _ = self.create_customer("courier")
        stranger, _ = self.create_customer("stranger")
        buyer_headers = {"Authorization": f"Bearer {buyer['access_token']}"}
        seller_headers = {"Authorization": f"Bearer {seller['access_token']}"}
        courier_headers = {"Authorization": f"Bearer {courier['access_token']}"}
        stranger_headers = {"Authorization": f"Bearer {stranger['access_token']}"}

        for account, role in ((seller, "seller"), (courier, "courier")):
            response = self.client.patch(
                f"/api/admin/users/{account['user']['id']}/role",
                headers=self.admin_headers,
                json={"role": role},
            )
            self.assertEqual(response.status_code, 200, response.text)

        product = self.client.get("/api/products").json()["items"][0]
        self.client.put(
            f"/api/cart/items/{product['id']}",
            headers=buyer_headers,
            json={"quantity": 1},
        )
        order_response = self.client.post(
            "/api/checkout",
            headers=buyer_headers,
            json={
                "recipient_name": "Buyer Test",
                "phone": "081234567890",
                "address": "Jalan Pesanan Nomor 10",
                "notes": "",
                "payment_method": "retail",
            },
        )
        self.assertEqual(order_response.status_code, 201, order_response.text)
        order = order_response.json()

        for role, account, endpoint, key in (
            ("seller", seller, "seller", "seller_id"),
            ("courier", courier, "courier", "courier_id"),
        ):
            assignment = self.client.patch(
                f"/api/admin/orders/{order['id']}/{endpoint}",
                headers=self.admin_headers,
                json={key: account["user"]["id"]},
            )
            self.assertEqual(assignment.status_code, 200, assignment.text)
        self.assertEqual(self.client.get("/api/work/orders", headers=seller_headers).json()["items"], [])
        paid = self.client.post(f"/api/orders/{order['id']}/pay", headers=buyer_headers, json={"paid": True})
        self.assertEqual(paid.status_code, 200, paid.text)
        seller_order = self.client.get("/api/work/orders", headers=seller_headers).json()["items"][0]
        self.assertEqual(seller_order["id"], order["id"])
        self.assertEqual(seller_order["payment_status"], "paid")
        self.assertIs(seller_order["payment_is_demo"], True)

        unauthorized_chat = self.client.get(
            f"/api/orders/{order['id']}/messages", headers=stranger_headers
        )
        self.assertEqual(unauthorized_chat.status_code, 403)
        unauthorized_tracking = self.client.patch(
            f"/api/orders/{order['id']}/tracking",
            headers=stranger_headers,
            json={"status": "packed", "tracking_number": ""},
        )
        self.assertEqual(unauthorized_tracking.status_code, 403)

        seller_message = self.client.post(
            f"/api/orders/{order['id']}/messages",
            headers=seller_headers,
            json={"message": "Pesanan mulai diproses."},
        )
        self.assertEqual(seller_message.status_code, 201, seller_message.text)
        buyer_messages = self.client.get(
            f"/api/orders/{order['id']}/messages", headers=buyer_headers
        ).json()["items"]
        self.assertEqual(buyer_messages[0]["message"], "Pesanan mulai diproses.")

        packed = self.client.patch(
            f"/api/orders/{order['id']}/tracking",
            headers=seller_headers,
            json={"status": "packed", "tracking_number": ""},
        )
        self.assertEqual(packed.status_code, 200, packed.text)
        missing_tracking = self.client.patch(
            f"/api/orders/{order['id']}/tracking",
            headers=courier_headers,
            json={"status": "shipped", "tracking_number": ""},
        )
        self.assertEqual(missing_tracking.status_code, 422)
        shipped = self.client.patch(
            f"/api/orders/{order['id']}/tracking",
            headers=courier_headers,
            json={"status": "shipped", "tracking_number": "SRS123456"},
        )
        self.assertEqual(shipped.status_code, 200, shipped.text)
        delivered = self.client.patch(
            f"/api/orders/{order['id']}/tracking",
            headers=courier_headers,
            json={"status": "delivered", "tracking_number": ""},
        )
        self.assertEqual(delivered.status_code, 200, delivered.text)
        self.assertEqual(delivered.json()["status"], "delivered")

    def test_cod_order_can_be_fulfilled_before_payment(self):
        buyer, _ = self.create_customer("cod")
        seller, _ = self.create_customer("codseller")
        courier, _ = self.create_customer("codcourier")
        buyer_headers = {"Authorization": f"Bearer {buyer['access_token']}"}
        seller_headers = {"Authorization": f"Bearer {seller['access_token']}"}
        courier_headers = {"Authorization": f"Bearer {courier['access_token']}"}
        for account, account_role in ((seller, "seller"), (courier, "courier")):
            role = self.client.patch(
                f"/api/admin/users/{account['user']['id']}/role",
                headers=self.admin_headers,
                json={"role": account_role},
            )
            self.assertEqual(role.status_code, 200, role.text)
        product = self.client.get("/api/products").json()["items"][0]
        self.client.put(
            f"/api/cart/items/{product['id']}",
            headers=buyer_headers,
            json={"quantity": 1},
        )
        created = self.client.post(
            "/api/checkout",
            headers=buyer_headers,
            json={
                "recipient_name": "Buyer COD",
                "phone": "081234567890",
                "address": "Jalan COD Nomor 10",
                "notes": "",
                "payment_method": "cod",
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        order = created.json()
        self.assertEqual(order["status"], "approved")
        self.assertEqual(order["payment_status"], "pending")
        premature_review = self.client.post(
            f"/api/products/{product['id']}/reviews",
            headers=buyer_headers,
            json={"rating": 5, "comment": "Pesanan belum diterima."},
        )
        self.assertEqual(premature_review.status_code, 403)
        assigned = self.client.patch(
            f"/api/admin/orders/{order['id']}/seller",
            headers=self.admin_headers,
            json={"seller_id": seller["user"]["id"]},
        )
        self.assertEqual(assigned.status_code, 200, assigned.text)
        assigned_courier = self.client.patch(
            f"/api/admin/orders/{order['id']}/courier",
            headers=self.admin_headers,
            json={"courier_id": courier["user"]["id"]},
        )
        self.assertEqual(assigned_courier.status_code, 200, assigned_courier.text)
        seller_orders = self.client.get("/api/work/orders", headers=seller_headers)
        self.assertEqual(seller_orders.status_code, 200, seller_orders.text)
        self.assertEqual([item["id"] for item in seller_orders.json()["items"]], [order["id"]])
        packed = self.client.patch(
            f"/api/orders/{order['id']}/tracking",
            headers=seller_headers,
            json={"status": "packed", "tracking_number": ""},
        )
        self.assertEqual(packed.status_code, 200, packed.text)
        self.client.patch(
            f"/api/orders/{order['id']}/tracking",
            headers=courier_headers,
            json={"status": "shipped", "tracking_number": "SRS-COD-123"},
        )
        delivered = self.client.patch(
            f"/api/orders/{order['id']}/tracking",
            headers=courier_headers,
            json={"status": "delivered", "tracking_number": ""},
        )
        self.assertEqual(delivered.status_code, 200, delivered.text)
        self.assertEqual(delivered.json()["payment_status"], "paid")
        review = self.client.post(
            f"/api/products/{product['id']}/reviews",
            headers=buyer_headers,
            json={"rating": 5, "comment": "Pesanan diterima dengan baik."},
        )
        self.assertEqual(review.status_code, 201, review.text)

    def test_security_headers_add_csp_and_frame_protection(self):
        response = self.client.get("/")
        csp = response.headers.get("content-security-policy")
        self.assertTrue(csp, "CSP missing")
        for directive in ("default-src 'self'", "frame-ancestors 'none'", "object-src 'none'", "base-uri 'self'"):
            self.assertIn(directive, csp)
        self.assertEqual(response.headers.get("referrer-policy"), "no-referrer")

    def test_session_is_bound_to_the_device_that_created_it(self):
        session, username = self.create_customer("device")
        headers = {"Authorization": f"Bearer {session['access_token']}"}
        refresh_headers = {"Authorization": f"Bearer {session['refresh_token']}"}
        self.assertEqual(self.client.get("/api/auth/me", headers=headers).status_code, 200)

        stolen = dict(headers)
        stolen["User-Agent"] = "attacker-script/1.0"
        response = self.client.get("/api/auth/me", headers=stolen)
        self.assertEqual(response.status_code, 401, response.text)

        # The mismatch revokes the session outright; the original token is dead too.
        self.assertEqual(self.client.get("/api/auth/me", headers=headers).status_code, 401)
        self.assertEqual(self.client.post("/api/auth/refresh", headers=refresh_headers).status_code, 401)
        self.assertIn("session_device_mismatch", self.read_security_log())

    def test_throttle_follows_the_identity_not_just_the_ip(self):
        # A rotating attacker changes IP/user agent but not the target username.
        status = None
        for attempt in range(10):
            response = self.client.post(
                "/api/auth/login",
                headers={"User-Agent": f"proxy-{attempt}/1.0"},
                json={"username": "ghost_account", "password": "WrongPass123!"},
            )
            status = response.status_code
            self.assertIn(status, (401, 429))
            if status == 429:
                break
        self.assertEqual(status, 429, "identity throttle never engaged across rotating devices")
        blocked = response
        self.assertTrue(int(blocked.headers.get("retry-after", "0")) > 0)
        # Escalation is recorded for SIEM correlation.
        self.assertIn("login_throttled", self.read_security_log())
        # Another identity is untouched, so a shared gateway is not collateral damage.
        other = self.client.post(
            "/api/auth/login",
            headers={"User-Agent": "proxy-9/1.0"},
            json={"username": "someone_else", "password": "WrongPass123!"},
        )
        self.assertEqual(other.status_code, 401)

    def test_throttle_escalates_and_clears_on_success(self):
        for round_index in range(2):
            for attempt in range(9):
                self.client.post(
                    "/api/auth/login",
                    json={"username": "escalate", "password": "WrongPass123!"},
                )
            blocked = self.client.post("/api/auth/login", json={"username": "escalate", "password": "WrongPass123!"})
            self.assertEqual(blocked.status_code, 429)
            retry_after = int(blocked.headers.get("retry-after", "0"))
            if round_index == 0:
                self.assertLessEqual(retry_after, 60)
                with shop.get_db() as conn:
                    conn.execute("UPDATE store_throttle SET blocked_until = NULL")
            else:
                self.assertGreater(retry_after, 60)

        # Registering and signing in clears the counters.
        sent = self.client.post("/api/auth/email-code", json={"email": "escalate@example.test"})
        self.assertEqual(sent.status_code, 200, sent.text)
        code = self.mock_email.call_args.args[1]
        created = self.client.post("/api/auth/register", json={
            "full_name": "Escalate Buyer", "username": "escalate", "email": "escalate@example.test",
            "password": "GoodPass123!", "email_code": code,
        })
        self.assertEqual(created.status_code, 201, created.text)
        with shop.get_db() as conn:
            conn.execute("UPDATE store_throttle SET blocked_until = NULL")
        self.assertEqual(self.client.post("/api/auth/login", json={"username": "escalate", "password": "GoodPass123!"}).status_code, 200)
        with shop.get_db() as conn:
            row = conn.execute("SELECT COUNT(*) FROM store_throttle WHERE key = 'user:escalate'").fetchone()[0]
        self.assertEqual(row, 0, "successful login should clear throttle state")

    def test_profile_photo_is_private_and_can_be_replaced_or_deleted(self):
        from io import BytesIO
        from PIL import Image

        customer, _ = self.create_customer("photo")
        headers = {"Authorization": f"Bearer {customer['access_token']}"}
        route = "/api/auth/me/avatar"
        buf = BytesIO()
        Image.new("RGB", (50, 30), "red").save(buf, format="PNG")
        self.assertEqual(self.client.put(route, content=buf.getvalue()).status_code, 401)
        self.assertEqual(self.client.put(route, headers=headers, content=buf.getvalue()).status_code, 200)
        photo = self.client.get(route, headers=headers)
        self.assertEqual(photo.status_code, 200)
        self.assertEqual(photo.headers["content-type"], "image/webp")
        self.assertEqual(Image.open(BytesIO(photo.content)).size, (256, 256))
        self.assertEqual(self.client.get(route, headers=self.admin_headers).status_code, 404)
        self.assertEqual(self.client.put(route, headers=headers, content=b"not an image").status_code, 415)
        self.assertEqual(self.client.put(route, headers=headers, content=b"x" * (3 * 1024 * 1024 + 1)).status_code, 413)
        self.assertEqual(self.client.get(route, headers=headers).content, photo.content)
        buf = BytesIO()
        Image.new("RGB", (30, 50), "blue").save(buf, format="JPEG")
        self.assertEqual(self.client.put(route, headers=headers, content=buf.getvalue()).status_code, 200)
        self.assertNotEqual(self.client.get(route, headers=headers).content, photo.content)
        self.assertEqual(self.client.delete(route, headers=headers).status_code, 200)
        self.assertEqual(self.client.get(route, headers=headers).status_code, 404)

    def test_admin_product_upload_and_customer_account_deactivation(self):
        customer, username = self.create_customer("3")
        png = (
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde"
        )
        created = self.client.post(
            "/api/admin/products",
            headers=self.admin_headers,
            data={
                "name": "Lampu Meja Uji",
                "description": "Lampu kecil untuk pengujian katalog.",
                "price": "259000",
                "stock": "4",
                "category": "Lighting",
            },
            files={"image": ("lamp.png", png, "image/png")},
        )
        self.assertEqual(created.status_code, 201, created.text)
        product_id = created.json()["id"]
        product = self.client.get(f"/api/products/{product_id}").json()
        self.assertTrue(product["image_url"].startswith("/media/products/"))

        archived = self.client.delete(
            f"/api/admin/products/{product_id}", headers=self.admin_headers
        )
        self.assertEqual(archived.status_code, 200, archived.text)
        self.assertEqual(self.client.get(f"/api/products/{product_id}").status_code, 404)

        customer_id = customer["user"]["id"]
        deactivated = self.client.patch(
            f"/api/admin/users/{customer_id}",
            headers=self.admin_headers,
            json={"active": False},
        )
        self.assertEqual(deactivated.status_code, 200, deactivated.text)
        login = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": "CustomerPass123!"},
        )
        self.assertEqual(login.status_code, 401)


if __name__ == "__main__":
    unittest.main()
