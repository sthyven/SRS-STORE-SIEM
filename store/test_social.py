import os
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

_TEMP = tempfile.TemporaryDirectory(prefix="umbrella-social-")
os.environ["JWT_SECRET"] = "store-test-signing-secret-that-is-long-enough-123456"
os.environ["STORE_DATA_DIR"] = _TEMP.name
os.environ["STORE_DB_PATH"] = os.path.join(_TEMP.name, "store.db")

from fastapi.testclient import TestClient

from store import main as shop
from store import social


def tearDownModule():
    for handler in list(shop.store_logger.handlers):
        handler.close()
        shop.store_logger.removeHandler(handler)
    _TEMP.cleanup()


class GoogleFlowTests(unittest.TestCase):
    """Exercise the OAuth contract without contacting Google."""

    def setUp(self):
        self.client = TestClient(shop.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        env = {
            "GOOGLE_CLIENT_ID": "client-id.apps.googleusercontent.com",
            "GOOGLE_CLIENT_SECRET": "test-secret",
            "STORE_PUBLIC_ORIGIN": "http://localhost:8001",
        }
        patcher = patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_providers_report_configuration_honestly(self):
        self.assertEqual(self.client.get("/api/auth/providers").json(), {"google": True, "smtp": False})
        with patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "", "SMTP_HOST": "smtp.example.test", "SMTP_FROM": "a@example.test"}):
            self.assertEqual(self.client.get("/api/auth/providers").json(), {"google": False, "smtp": True})

    def test_insecure_public_origin_is_rejected(self):
        with patch.dict(os.environ, {"STORE_PUBLIC_ORIGIN": "http://store.example.test"}):
            self.assertIsNone(social.config())
            self.assertEqual(self.client.get("/api/auth/google/start").status_code, 503)

    def test_start_sets_pkce_cookie_and_rejects_tampered_state(self):
        start = self.client.get("/api/auth/google/start", follow_redirects=False)
        self.assertEqual(start.status_code, 303)
        query = parse_qs(urlsplit(start.headers["location"]).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["scope"], ["openid email profile"])
        self.assertTrue(query["state"][0] and query["nonce"][0])
        cookie = start.cookies.get("umbrella_google_flow")
        self.assertTrue(cookie)
        tampered = self.client.get(
            "/api/auth/google/callback?state=forged&code=abc",
            cookies={"umbrella_google_flow": cookie},
            follow_redirects=False,
        )
        self.assertEqual(tampered.headers["location"], "/?social=error")

    def test_callback_creates_customer_once_and_never_links_existing_email(self):
        start = self.client.get("/api/auth/google/start", follow_redirects=False)
        cookie = str(start.cookies.get("umbrella_google_flow") or "")
        params = parse_qs(urlsplit(start.headers["location"]).query)
        state, nonce = params["state"][0], params["nonce"][0]
        claims = {"sub": "google-sub-1", "email": "baru@example.test", "email_verified": True,
                  "name": "Nama Baru", "nonce": nonce}
        with patch.object(social, "exchange", return_value=claims):
            done = self.client.get(
                f"/api/auth/google/callback?state={state}&code=abc",
                cookies={"umbrella_google_flow": cookie},
                follow_redirects=False,
            )
        self.assertEqual(done.headers["location"], "/?social=success")
        handoff = str(done.cookies.get("umbrella_google_flow") or "")
        session = self.client.post("/api/auth/google/session", cookies={"umbrella_google_flow": handoff})
        self.assertEqual(session.status_code, 200, session.text)
        self.assertEqual(session.json()["user"]["email"], "baru@example.test")
        self.assertEqual(session.json()["user"]["role"], "customer")
        replay = self.client.post("/api/auth/google/session", cookies={"umbrella_google_flow": handoff})
        self.assertEqual(replay.status_code, 401)

        # A second Google identity reusing an existing store email must not take over that account.
        other = self.client.get("/api/auth/google/start", follow_redirects=False)
        other_params = parse_qs(urlsplit(other.headers["location"]).query)
        state = other_params["state"][0]
        with patch.object(social, "exchange", return_value={**claims, "sub": "google-sub-2", "nonce": other_params["nonce"][0]}):
            blocked = self.client.get(
                f"/api/auth/google/callback?state={state}&code=abc",
                cookies={"umbrella_google_flow": str(other.cookies.get("umbrella_google_flow") or "")},
                follow_redirects=False,
            )
        self.assertEqual(blocked.headers["location"], "/?social=error")

    def test_unverified_email_or_bad_nonce_is_refused(self):
        start = self.client.get("/api/auth/google/start", follow_redirects=False)
        cookie = str(start.cookies.get("umbrella_google_flow") or "")
        params = parse_qs(urlsplit(start.headers["location"]).query)
        state = params["state"][0]
        with patch.object(social, "exchange", return_value={"sub": "s", "email": "x@example.test",
                                                           "email_verified": False, "nonce": params["nonce"][0]}):
            result = self.client.get(
                f"/api/auth/google/callback?state={state}&code=abc",
                cookies={"umbrella_google_flow": cookie},
                follow_redirects=False,
            )
        self.assertEqual(result.headers["location"], "/?social=error")

    def test_state_cannot_be_replayed(self):
        start = self.client.get("/api/auth/google/start", follow_redirects=False)
        cookie = str(start.cookies.get("umbrella_google_flow") or "")
        params = parse_qs(urlsplit(start.headers["location"]).query)
        state = params["state"][0]
        claims = {"sub": "google-sub-3", "email": "c@example.test", "email_verified": True, "nonce": params["nonce"][0]}
        with patch.object(social, "exchange", return_value=claims):
            self.client.get(
                f"/api/auth/google/callback?state={state}&code=abc",
                cookies={"umbrella_google_flow": cookie},
                follow_redirects=False,
            )
        second = self.client.get(
            f"/api/auth/google/callback?state={state}&code=abc",
            cookies={"umbrella_google_flow": cookie},
            follow_redirects=False,
        )
        self.assertEqual(second.headers["location"], "/?social=error")
