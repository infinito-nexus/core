from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-svc-logout/files/shell/backchannel_failures.sh"
FIXTURES = Path(__file__).parent / "fixtures"
REQUIRED = {"SINCE": "1731442394.25", "SERVICE": "keycloak", "SWARM": "false"}


class TestBackchannelFailures(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("container", "timeout"):
            (root / name).symlink_to(FIXTURES / f"{name}.sh")
        self.calls = root / "calls"
        self.env = {
            "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
            "CALLS": str(self.calls),
            **REQUIRED,
        }

    def collect(self, dropped: str) -> int:
        return subprocess.run(
            ["bash", str(SCRIPT)],
            env={key: value for key, value in self.env.items() if key != dropped},
            capture_output=True,
            timeout=20,
            check=False,
        ).returncode

    def test_a_log_that_is_cut_off_by_the_time_limit_does_not_pass_as_empty(
        self,
    ) -> None:
        self.assertNotEqual(self.collect(dropped=""), 0)
        self.assertTrue(self.calls.exists())

    def test_a_missing_value_fails_before_any_log_is_read(self) -> None:
        for key in REQUIRED:
            with self.subTest(key=key):
                self.calls.unlink(missing_ok=True)
                self.assertNotEqual(self.collect(dropped=key), 0)
                self.assertFalse(self.calls.exists())


if __name__ == "__main__":
    unittest.main()
