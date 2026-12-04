"""Google sign-in flow tests. Provider network calls are replaced by a stub;
real Google verification (signature, issuer, nonce) is covered by social.exchange."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

os.environ.setdefault("JWT_SECRET", "store-test-signing-secret-that-is-long-enough-123456")
os.environ.setdefault("INITIAL_ADMIN_USERNAME", "store_admin_test")
os.environ.setdefault("INITIAL_ADMIN_PASSWORD", "StoreAdminPass123!")
os.environ.setdefault("INITIAL_ADMIN_EMAIL", "store-admin@example.test")
_TEST_DATA = tempfile.TemporaryDirectory(prefix="srs-google-tests-")
os.environ["STORE_DATA_DIR"] = _TEST_DATA.name

from fastapi.testclient import TestClient

from store import main as shop
from store import social

GOOGLE_ENV = {
    "GOOGLE_CLIENT_ID": "test-client.apps.googleusercontent.com",
    "GOOGLE_CLIENT_SECRET": "test-secret",
    "STORE_PUBLIC_ORIGIN": "http://localhost:8001",
}


def tearDownModule():
    for handler in list(shop.store_logger.handlers):
        handler.close()
        shop.store_logger.removeHandler(handler)
    _TEST_DATA.cleanup()


class GoogleAuthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="srs-google-db-")
        root = Path(self.temp.name)
        shop.STORE_DATA_DIR = root
        shop.STORE_DB_PATH = root / "store.db"
        shop.PRODUCT_MEDIA_DIR = root / "media" / "products"
        shop.PROOF_MEDIA_DIR = root / "private" / "payment-proofs"
        shop.PRODUCT_MEDIA_DIR.mkdir(parents=True)
        shop.PROOF_MEDIA_DIR.mkdir(parents=True)
        self.env = patch.dict(os.environ, GOOGLE_ENV)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.claims = {
            "sub": "google-subject-1", "email": "buyer@example.test",
            "email_verified": True, "name": "Buyer Google",
        }
        exchange = patch.object(social, "exchange", side_effect=lambda *a: {**self.claims, "nonce": a[3]})
        self.exchange = exchange.start()
        self.addCleanup(exchange.stop)
        self.client = TestClient(shop.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def start(self):
        response = self.client.get("/api/auth/google/start", follow_redirects=False)
        self.assertEqual(response.status_code, 303, response.text)
        query = parse_qs(urlsplit(response.headers["location"]).query)
        return query["state"][0]

    def callback(self, state=None):
        return self.client.get(
            "/api/auth/google/callback",
            params={"state": state if state is not None else self.start(), "code": "auth-code"},
            follow_redirects=False,
        )

    def session(self):
        return self.client.post("/api/auth/google/session")

    def test_providers_report_google_and_mail_configuration(self):
        with patch.dict(os.environ, {"SMTP_HOST": "smtp.example.test", "SMTP_FROM": "halo@example.test"}):
            self.assertEqual(self.client.get("/api/auth/providers").json(), {"google": True, "smtp": True})
        with patch.dict(os.environ, {"SMTP_HOST": "", "SMTP_FROM": ""}):
            self.assertEqual(self.client.get("/api/auth/providers").json(), {"google": True, "smtp": False})

    def test_unconfigured_google_fails_closed(self):
        with patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": ""}):
            self.assertEqual(self.client.get("/api/auth/providers").json()["google"], False)
            self.assertEqual(self.client.get("/api/auth/google/start", follow_redirects=False).status_code, 503)
            self.assertEqual(self.callback(state="anything").status_code, 303)
            self.assertIn("social=error", self.callback(state="anything").headers["location"])
            self.assertEqual(self.session().status_code, 401)

    def test_google_creates_account_and_issues_one_time_session(self):
        self.assertEqual(self.client.get("/api/auth/google/start", follow_redirects=False).status_code, 303)
        response = self.callback()
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], "/?social=success")
        session = self.session()
        self.assertEqual(session.status_code, 200, session.text)
        body = session.json()
        self.assertEqual(body["user"]["email"], "buyer@example.test")
        self.assertEqual(body["user"]["role"], "customer")
        self.assertNotIn("password_hash", body["user"])
        me = self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
        self.assertEqual(me.status_code, 200)
        self.assertEqual(self.session().status_code, 401, "handoff must be single use")

    def test_state_mismatch_and_bad_code_never_create_a_session(self):
        self.start()
        self.assertEqual(self.callback(state="not-the-state").headers["location"], "/?social=error")
        self.assertEqual(self.session().status_code, 401)
        self.assertEqual(self.client.get("/api/auth/google/callback", follow_redirects=False).status_code, 303)
        self.assertEqual(self.session().status_code, 401)
        self.exchange.assert_not_called()

    def test_existing_email_is_never_linked_without_google(self):
        with self.client as client:
            pass
        registered = self.client.post("/api/auth/register", json={
            "full_name": "Local Buyer", "username": "localbuyer", "email": "buyer@example.test",
            "password": "LocalPass123!", "email_code": "000000",
        })
        self.assertEqual(registered.status_code, 422)  # OTP is required; seed directly instead.
        with shop.get_db() as conn:
            conn.execute(
                "INSERT INTO store_users (full_name, username, email, password_hash, created_at) VALUES (?,?,?,?,?)",
                ("Local Buyer", "localbuyer", "buyer@example.test", shop.PASSWORDS.hash("LocalPass123!"), shop.utc_now()),
            )
        response = self.callback()
        self.assertEqual(response.headers["location"], "/?social=error")
        self.assertEqual(self.session().status_code, 401)
        with shop.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM store_google_accounts").fetchone()[0], 0)

    def test_returning_google_user_reuses_account_and_inactive_user_is_blocked(self):
        first = self.callback()
        self.assertEqual(first.headers["location"], "/?social=success")
        self.assertEqual(self.session().status_code, 200)
        with shop.get_db() as conn:
            user_id = conn.execute("SELECT id FROM store_users WHERE email = ?", ("buyer@example.test",)).fetchone()[0]
        second = self.callback()
        self.assertEqual(second.headers["location"], "/?social=success")
        self.assertEqual(self.session().status_code, 200)
        with shop.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM store_users WHERE role = 'customer'").fetchone()[0], 1)
        with shop.get_db() as conn:
            conn.execute("UPDATE store_users SET active = 0 WHERE id = ?", (user_id,))
        self.assertEqual(self.callback().headers["location"], "/?social=error")
        self.assertEqual(self.session().status_code, 401)

    def test_google_account_cannot_escalate_role(self):
        self.callback()
        self.session()
        with shop.get_db() as conn:
            conn.execute("UPDATE store_users SET role = 'admin' WHERE email = ?", ("buyer@example.test",))
        self.assertEqual(self.callback().headers["location"], "/?social=error")
        self.assertEqual(self.session().status_code, 401)