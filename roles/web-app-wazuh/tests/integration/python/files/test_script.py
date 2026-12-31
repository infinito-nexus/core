# covers: roles/web-app-wazuh/files/python/script.py
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-wazuh/files/python/script.py"


class TestACertificateNearItsEndIsReported(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.certs = Path(tmp.name)

    def _certificate(self, name: str, days: int) -> None:
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-subj",
                f"/CN={name}",
                "-days",
                str(days),
                "-keyout",
                str(self.certs / f"{name}-key.pem"),
                "-out",
                str(self.certs / f"{name}.pem"),
            ],
            capture_output=True,
            check=True,
        )

    def _report(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(self.certs), "30"],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_the_certificate_that_ends_is_named_and_the_other_is_not(self) -> None:
        self._certificate("wazuh.dashboard", 29)
        self._certificate("wazuh.manager-remoted", 31)
        done = self._report()
        self.assertEqual(1, done.returncode)
        self.assertIn("wazuh.dashboard.pem", done.stdout)
        self.assertNotIn("wazuh.manager-remoted", done.stdout)

    def test_certificates_that_last_are_no_fault(self) -> None:
        self._certificate("wazuh.dashboard", 31)
        self.assertEqual(0, self._report().returncode)

    def test_a_directory_without_a_certificate_is_a_fault(self) -> None:
        self.assertEqual(1, self._report().returncode)

    def test_an_unreadable_certificate_is_a_fault(self) -> None:
        (self.certs / "wazuh.dashboard.pem").write_text("damaged")
        self.assertNotEqual(0, self._report().returncode)


if __name__ == "__main__":
    unittest.main()
