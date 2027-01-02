# covers: roles/web-app-nod/files/shell/firewall.sh roles/web-app-nod/tests/integration/python/**
"""Runs ``firewall.sh`` with stand-ins for ``iptables-restore`` and for the firewall of upstream."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-nod/files/shell/firewall.sh"
FIXTURES = Path(__file__).parent / "fixtures"
STAND_INS = {
    "iptables-restore": "iptables.sh",
    "nod-workspace-network": "upstream_firewall.sh",
}
HOST_ADDRESSES = "198.51.100.9,203.0.113.7"
RESTORE_ACCEPTED = 0
RESTORE_REFUSED = 4


class TestFirewall(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name, fixture in STAND_INS.items():
            shutil.copy(FIXTURES / fixture, self.bin / name)
            (self.bin / name).chmod(0o755)
        self.rules = self.root / "rules"
        self.started = self.root / "started"

    def run_script(
        self, restore_status: int, **environment: str
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(SCRIPT)],
            env={
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "RESTORE_STATUS": str(restore_status),
                "RULES_FILE": str(self.rules),
                "STARTED_FILE": str(self.started),
                **environment,
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def test_every_address_of_the_host_is_dropped_outside_the_filter_table(
        self,
    ) -> None:
        self.run_script(RESTORE_ACCEPTED, NOD_HOST_ADDRESSES=HOST_ADDRESSES)
        rules = read_text(str(self.rules)).splitlines()
        self.assertEqual(rules[0], "*mangle")
        self.assertIn(f"-A OUTPUT ! -o lo -d {HOST_ADDRESSES} -j DROP", rules)
        self.assertEqual(rules[-1], "COMMIT")

    def test_the_firewall_of_upstream_starts_once_the_rules_are_accepted(self) -> None:
        result = self.run_script(RESTORE_ACCEPTED, NOD_HOST_ADDRESSES=HOST_ADDRESSES)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(read_text(str(self.started)), read_text(str(self.rules)))

    def test_without_an_address_nothing_starts(self) -> None:
        self.assertNotEqual(self.run_script(RESTORE_ACCEPTED).returncode, 0)
        self.assertFalse(self.rules.exists())
        self.assertFalse(self.started.exists())

    def test_a_refused_rule_set_never_reaches_the_firewall_of_upstream(self) -> None:
        result = self.run_script(RESTORE_REFUSED, NOD_HOST_ADDRESSES=HOST_ADDRESSES)
        self.assertEqual(result.returncode, RESTORE_REFUSED)
        self.assertFalse(self.started.exists())


if __name__ == "__main__":
    unittest.main()
