"""Contract between the storefront security log and the Wazuh ruleset."""
import json
import logging
import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

_TEMP = tempfile.TemporaryDirectory(prefix="umbrella-siem-")
os.environ["JWT_SECRET"] = "store-test-signing-secret-that-is-long-enough-123456"
os.environ.setdefault("INITIAL_ADMIN_USERNAME", "siem_admin")
os.environ.setdefault("INITIAL_ADMIN_PASSWORD", "SiemAdminPass123!")
os.environ["STORE_DATA_DIR"] = _TEMP.name
os.environ["STORE_DB_PATH"] = os.path.join(_TEMP.name, "store.db")

from fastapi.testclient import TestClient

from store import main as shop

RULE_DIR = Path(__file__).resolve().parent.parent / "config" / "wazuh_manager"
RULE_FILES = (RULE_DIR / "local_rules.xml", RULE_DIR / "umbrella_store_rules.xml")


def tearDownModule():
    # The store logger keeps the temp log open; close it before removing the directory.
    for handler in list(shop.store_logger.handlers):
        handler.close()
        shop.store_logger.removeHandler(handler)
    _TEMP.cleanup()


class SecurityLogContractTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(shop.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        # Isolated logger: this module must not depend on another module's handlers.
        self.path = Path(_TEMP.name) / "siem-events.log"
        self.path.write_text("", encoding="utf-8")
        self.logger = logging.getLogger(f"siem-test-{id(self)}")
        self.logger.handlers.clear()
        handler = logging.FileHandler(self.path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(message)s"))
        self.logger.addHandler(handler)
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        patcher = patch.object(shop, "store_logger", self.logger)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(handler.close)

    def log_lines(self):
        for handler in self.logger.handlers:
            handler.flush()
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def test_failed_login_writes_json_event_without_secrets(self):
        self.client.post("/api/auth/login", json={"username": "ghost", "password": "WrongPass123!"})
        records = [record for record in self.log_lines() if record.get("event") == "login_failed"]
        self.assertTrue(records, "failed login was not logged")
        record = records[-1]
        self.assertEqual(record["username"], "ghost")
        self.assertIn("ip", record)
        self.assertIn("timestamp", record)
        serialized = json.dumps(record).lower()
        for secret in ("wrongpass123", "password", "token", "otp", "email_code"):
            self.assertNotIn(secret, serialized)
        self.assertEqual(set(record) & {"password", "password_hash", "code", "refresh_token"}, set())

    def test_rules_target_the_logged_events_and_never_auto_block_shoppers(self):
        roots = [ET.parse(path).getroot() for path in RULE_FILES]
        all_rules = [rule for root in roots for rule in root.iter("rule")]
        rules = {rule.get("id"): rule for rule in all_rules}
        self.assertEqual(len(rules), len(all_rules), "duplicate rule id")
        patterns = [rule.findtext("field") for root in roots for rule in root.iter("rule") if rule.find("field") is not None]
        self.assertTrue(patterns)
        for pattern in patterns:
            self.assertTrue(pattern.startswith("^") and pattern.endswith("$"), f"unanchored pattern {pattern}")
            re.compile(pattern)
        self.assertTrue(any(re.fullmatch("^login_failed$", "login_failed") for pattern in patterns))
        # Storefront authentication must never feed the automatic firewall block.
        store_group = next(g for root in roots for g in root.iter("group") if "umbrella_store" in (g.get("name") or ""))
        store_rules = list(store_group.iter("rule"))
        self.assertTrue(store_rules)
        for rule in store_rules:
            self.assertNotIn("lab_auto_block", rule.findtext("group") or "", f"rule {rule.get('id')} would auto-block shoppers")
        ossec = (RULE_DIR / "ossec.conf").read_text(encoding="utf-8")
        self.assertIn("/store-security/store-security.log", ossec)