# covers: roles/web-app-wazuh/files/python/script.py
from __future__ import annotations

import io
import runpy
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from . import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-wazuh/files/python/script.py"
SECONDS_PER_DAY = 86400


class FakeOpenssl:
    def __init__(self, days_left: dict[str, int]) -> None:
        self.days_left = days_left

    def __call__(self, command, **_options):
        left = self.days_left[Path(command[command.index("-in") + 1]).stem]
        if "-enddate" in command:
            return subprocess.CompletedProcess(command, 0, f"notAfter={left} days")
        wanted = int(command[command.index("-checkend") + 1])
        return subprocess.CompletedProcess(
            command, 0 if left * SECONDS_PER_DAY > wanted else 1
        )


class TestTheReportNamesWhatEnds(unittest.TestCase):
    def _report(self, **days_left: int) -> tuple[int, str]:
        """
        Args:
            days_left: the certificates of the directory, by name.

        Returns:
            The exit code of the report and what it printed.
        """
        printed = io.StringIO()
        with tempfile.TemporaryDirectory() as certs:
            for name in days_left:
                (Path(certs) / f"{name}.pem").touch()
                (Path(certs) / f"{name}-key.pem").touch()
            with (
                patch("sys.argv", [str(SCRIPT), certs, "30"]),
                patch("subprocess.run", FakeOpenssl(days_left)),
                redirect_stdout(printed),
                self.assertRaises(SystemExit) as ended,
            ):
                runpy.run_path(str(SCRIPT), run_name="__main__")
        return ended.exception.code, printed.getvalue()

    def test_only_the_certificate_that_ends_is_named(self) -> None:
        code, printed = self._report(dashboard=29, manager=31)
        self.assertEqual(1, code)
        self.assertIn("dashboard.pem", printed)
        self.assertNotIn("manager.pem", printed)

    def test_certificates_that_last_are_no_fault(self) -> None:
        self.assertEqual(0, self._report(dashboard=31)[0])

    def test_a_directory_without_a_certificate_is_a_fault(self) -> None:
        self.assertEqual(1, self._report()[0])


if __name__ == "__main__":
    unittest.main()
