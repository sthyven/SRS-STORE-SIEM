import os
import subprocess
import unittest
from unittest.mock import patch

os.environ.setdefault("FIREWALL_API_TOKEN", "firewall-test-token")
os.environ.setdefault("LAB_BLOCK_CIDRS", "172.29.0.0/24")
os.environ.setdefault("LAB_EXCLUDED_IPS", "172.29.0.1,172.29.0.10")

from firewall import firewall_api


class FirewallApiTests(unittest.TestCase):
    def test_auto_block_is_allowlisted_and_expires_within_one_hour(self):
        calls = []

        def fake_iptables(*arguments):
            calls.append(arguments)
            if arguments == ("-S", "INPUT"):
                return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")
            return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")

        with patch.object(firewall_api, "run_iptables", side_effect=fake_iptables):
            result = firewall_api.apply_block("172.29.0.40", expires_in=3600)

        self.assertEqual(result["status"], "blocked")
        self.assertIsNotNone(result["expires_at"])
        self.assertIn("--comment", calls[-1])
        self.assertTrue(any(
            value.startswith(firewall_api.AUTO_BLOCK_COMMENT)
            for value in calls[-1]
        ))
        self.assertIn("-j", calls[-1])
        self.assertEqual(calls[-1][-1], "DROP")

    def test_auto_block_rejects_addresses_outside_lab_without_changing_firewall(self):
        with patch.object(firewall_api, "run_iptables") as run_iptables:
            with self.assertRaises(ValueError):
                firewall_api.apply_block("8.8.8.8", expires_in=3600)

        run_iptables.assert_not_called()

    def test_auto_block_rejects_durations_over_one_hour(self):
        with patch.object(firewall_api, "run_iptables") as run_iptables:
            with self.assertRaises(ValueError):
                firewall_api.apply_block("172.29.0.40", expires_in=3601)

        run_iptables.assert_not_called()

    def test_expired_auto_block_is_removed(self):
        expired_rule = (
            "-A INPUT -s 172.29.0.40/32 -m comment "
            "--comment srs-auto-block-until:100 -j DROP"
        )
        calls = []

        def fake_iptables(*arguments):
            calls.append(arguments)
            output = expired_rule if arguments == ("-S", "INPUT") else ""
            return subprocess.CompletedProcess(arguments, 0, stdout=output, stderr="")

        with patch.object(firewall_api, "run_iptables", side_effect=fake_iptables):
            firewall_api.expire_timed_blocks(now=101)

        self.assertIn(
            ("-D", "INPUT", "-s", "172.29.0.40/32", "-m", "comment",
             "--comment", "srs-auto-block-until:100", "-j", "DROP"),
            calls,
        )


if __name__ == "__main__":
    unittest.main()
