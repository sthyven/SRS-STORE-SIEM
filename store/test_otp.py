"""Store signup verification tests; SMTP is always replaced at the transport boundary."""

import hashlib
import os
import smtplib
import ssl
import sys
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, call, patch

from fastapi.testclient import TestClient


def setUpModule():
    if "store.main" in sys.modules:
        return
    root = tempfile.TemporaryDirectory(prefix="store-otp-module-")
    unittest.addModuleCleanup(root.cleanup)
    with patch.dict(os.environ, {
        "JWT_SECRET": "test-only-otp-signing-key-at-least-32-chars",
        "STORE_DATA_DIR": root.name,
    }):
        from store import main

    for handler in list(main.store_logger.handlers):
        unittest.addModuleCleanup(handler.close)
        unittest.addModuleCleanup(main.store_logger.removeHandler, handler)


class SignupOtpTests(unittest.TestCase):
    EMAIL = "buyer@example.test"
    CODE = "000073"
    SMTP_ENV = {
        "SMTP_HOST": "smtp.example.test",
        "SMTP_FROM": "store@example.test",
        "SMTP_USERNAME": "smtp-user",
        "SMTP_PASSWORD": "test-only-credential",
    }

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="store-otp-")))
        stack.enter_context(patch.dict(os.environ, {
            "INITIAL_ADMIN_USERNAME": "otp_test_admin",
            "INITIAL_ADMIN_PASSWORD": "OtpAdminPass1!",
            "INITIAL_ADMIN_EMAIL": "otp-admin@example.test",
            **self.SMTP_ENV,
        }))
        for key in ("SMTP_PORT", "SMTP_TLS_MODE"):
            os.environ.pop(key, None)
        # The existing suite may already have imported this module. Patch its database
        # path for each test without changing its import-time environment or globals.
        from store import main

        self.shop = main
        stack.enter_context(patch.object(main, "STORE_DB_PATH", root / "otp.db"))
        self.logger = stack.enter_context(patch.object(main, "store_logger"))
        stack.enter_context(patch.object(main.secrets, "randbelow", return_value=int(self.CODE)))
        self.transport = Mock()
        self.transport.send_message.return_value = {}
        self.smtp = stack.enter_context(patch.object(main.smtplib, "SMTP", return_value=self.transport))
        self.smtp_ssl = stack.enter_context(patch.object(main.smtplib, "SMTP_SSL", return_value=self.transport))
        self.client = stack.enter_context(TestClient(main.app))

    def request_code(self, email=None):
        return self.client.post("/api/auth/email-code", json={"email": email or self.EMAIL})

    def register(self, code):
        return self.client.post("/api/auth/register", json={
            "full_name": "OTP Test Buyer", "username": "otp_buyer", "email": self.EMAIL,
            "password": "ExamplePass123!", "email_code": code,
        })

    def row(self):
        with self.shop.get_db() as conn:
            return conn.execute("SELECT * FROM store_email_codes WHERE email = ?", (self.EMAIL,)).fetchone()

    def age_code(self, seconds):
        with self.shop.get_db() as conn:
            conn.execute("UPDATE store_email_codes SET sent_at = ? WHERE email = ?", (
                (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(), self.EMAIL,
            ))

    def test_default_starttls_precedes_auth_and_delivery(self):
        response = self.request_code(" Buyer@Example.Test ")
        self.assertEqual(response.status_code, 200, response.text)
        self.smtp.assert_called_once_with("smtp.example.test", 587, timeout=15)
        self.smtp_ssl.assert_not_called()
        calls = [item for item in self.transport.method_calls if item[0] in {"starttls", "login", "send_message"}]
        self.assertEqual([item[0] for item in calls], ["starttls", "login", "send_message"])
        self.assertEqual(calls[1], call.login("smtp-user", "test-only-credential"))
        context = calls[0].kwargs["context"]
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        message = calls[2].args[0]
        self.assertEqual(message["From"], "store@example.test")
        self.assertEqual(message["To"], self.EMAIL)
        self.assertIn(self.CODE, message.get_content())
        self.assertNotIn(self.CODE, response.text)

    def test_implicit_tls_uses_verified_context_and_default_port(self):
        os.environ["SMTP_TLS_MODE"] = "implicit"
        response = self.request_code()
        self.assertEqual(response.status_code, 200, response.text)
        self.smtp.assert_not_called()
        self.smtp_ssl.assert_called_once()
        self.assertEqual(self.smtp_ssl.call_args.args, ("smtp.example.test", 465))
        context = self.smtp_ssl.call_args.kwargs["context"]
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.transport.starttls.assert_not_called()
        self.transport.login.assert_called_once()

    def test_bad_configuration_returns_503_without_connecting(self):
        cases = ({"SMTP_HOST": ""}, {"SMTP_PORT": "bad"}, {"SMTP_PORT": "65536"},
                 {"SMTP_TLS_MODE": "plaintext"}, {"SMTP_PASSWORD": ""}, {"SMTP_FROM": "bad\nheader"})
        for invalid in cases:
            with self.subTest(invalid=invalid), patch.dict(os.environ, invalid):
                response = self.request_code()
                self.assertEqual(response.status_code, 503, response.text)
                self.assertNotIn(self.CODE, response.text)
                self.assertIsNone(self.row())
        self.smtp.assert_not_called()
        self.smtp_ssl.assert_not_called()

    def test_tls_failure_never_falls_back_or_logs_sensitive_details(self):
        self.transport.starttls.side_effect = smtplib.SMTPNotSupportedError(f"private {self.CODE} {self.EMAIL}")
        response = self.request_code()
        self.assertEqual(response.status_code, 503, response.text)
        self.transport.login.assert_not_called()
        self.transport.send_message.assert_not_called()
        self.smtp_ssl.assert_not_called()
        self.assertIsNone(self.row())
        log = str(self.logger.mock_calls)
        self.assertIn("smtp_delivery_failed", log)
        for sensitive in (self.CODE, self.EMAIL, self.SMTP_ENV["SMTP_PASSWORD"]):
            self.assertNotIn(sensitive, response.text + log)

    def test_plaintext_relay_is_only_allowed_on_a_private_host(self):
        os.environ.update(SMTP_HOST="mailpit", SMTP_PORT="1025", SMTP_TLS_MODE="none",
                          SMTP_USERNAME="", SMTP_PASSWORD="", SMTP_FROM="no-reply@umbrella.local")
        response = self.request_code()
        self.assertEqual(response.status_code, 200, response.text)
        self.smtp.assert_called_once_with("mailpit", 1025, timeout=15)
        self.smtp_ssl.assert_not_called()
        self.transport.starttls.assert_not_called()
        self.transport.send_message.assert_called_once()
        self.assertNotIn(self.CODE, response.text)

    def test_plaintext_mode_is_refused_for_a_public_provider(self):
        for host in ("smtp.gmail.com", "smtp.example.test", "8.8.8.8"):
            with self.subTest(host=host):
                os.environ.update(SMTP_HOST=host, SMTP_TLS_MODE="none",
                                  SMTP_USERNAME="", SMTP_PASSWORD="")
                response = self.request_code()
                self.assertEqual(response.status_code, 503, response.text)
                self.assertNotIn(self.CODE, response.text)
                self.assertIsNone(self.row())
        self.smtp.assert_not_called()
        self.smtp_ssl.assert_not_called()

    def test_loopback_ip_and_private_range_are_recognised(self):
        for host in ("127.0.0.1", "::1", "172.29.0.50", "10.0.0.4", "192.168.1.20", "localhost"):
            with self.subTest(host=host):
                self.assertTrue(self.shop.plaintext_relay_allowed(host))
        for host in ("smtp.gmail.com", "172.29.0.50.example.test", "0.0.0.0", "mailpit.example.test"):
            with self.subTest(host=host):
                self.assertFalse(self.shop.plaintext_relay_allowed(host))

    def test_relay_can_omit_both_credentials(self):
        os.environ.update(SMTP_USERNAME="", SMTP_PASSWORD="", SMTP_PORT="2525")
        self.assertEqual(self.request_code().status_code, 200)
        self.smtp.assert_called_once_with("smtp.example.test", 2525, timeout=15)
        self.transport.starttls.assert_called_once()
        self.transport.login.assert_not_called()

    def test_accepted_code_survives_disconnect_during_quit(self):
        self.transport.quit.side_effect = smtplib.SMTPServerDisconnected("closed after DATA")
        self.assertEqual(self.request_code().status_code, 200)
        self.transport.close.assert_called_once()
        self.assertEqual(self.register(self.CODE).status_code, 201)

    def test_code_is_keyed_and_consumed_after_signup(self):
        self.assertEqual(self.request_code().status_code, 200)
        digest = self.row()["code_hash"]
        self.assertNotEqual(digest, self.CODE)
        self.assertNotEqual(digest, hashlib.sha256(self.CODE.encode()).hexdigest())
        self.assertEqual(self.register(self.CODE).status_code, 201)
        self.assertIsNone(self.row())
        self.assertEqual(self.register(self.CODE).status_code, 422)
        self.assertEqual(self.request_code().status_code, 409)

    def test_malformed_code_is_not_echoed(self):
        response = self.register(self.CODE + "bad")
        self.assertEqual(response.status_code, 422)
        self.assertNotIn(self.CODE, response.text)
        self.assertNotIn("ExamplePass123!", response.text)

    def test_failed_resend_preserves_previous_code(self):
        self.assertEqual(self.request_code().status_code, 200)
        self.age_code(61)
        previous = dict(self.row())
        self.transport.send_message.side_effect = smtplib.SMTPDataError(451, b"retry later")
        self.assertEqual(self.request_code().status_code, 503)
        self.assertEqual(dict(self.row()), previous)
        self.assertEqual(self.register(self.CODE).status_code, 201)

    def test_cooldown_then_successful_resend_invalidates_previous_code(self):
        self.assertEqual(self.request_code().status_code, 200)
        self.assertEqual(self.request_code().status_code, 429)
        self.transport.send_message.assert_called_once()
        self.age_code(61)
        with patch.object(self.shop.secrets, "randbelow", return_value=74):
            self.assertEqual(self.request_code().status_code, 200)
        self.assertEqual(self.register(self.CODE).status_code, 422)
        self.assertEqual(self.register("000074").status_code, 201)

    def test_five_wrong_codes_block_correct_code(self):
        self.assertEqual(self.request_code().status_code, 200)
        for count in range(1, 6):
            self.assertEqual(self.register("100000").status_code, 422)
            self.assertEqual(self.row()["attempts"], count)
        self.assertEqual(self.register(self.CODE).status_code, 422)

    def test_expired_code_is_rejected(self):
        self.assertEqual(self.request_code().status_code, 200)
        with self.shop.get_db() as conn:
            conn.execute("UPDATE store_email_codes SET expires_at = ? WHERE email = ?", (
                (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), self.EMAIL,
            ))
        self.assertEqual(self.register(self.CODE).status_code, 422)
        self.assertEqual(self.row()["attempts"], 0)
