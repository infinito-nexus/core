from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = "scripts/tests/unit/javascript.sh"
LEDGER_LIB = "scripts/tests/ledger/lib.sh"
FIXTURES = Path(__file__).parent / "fixtures"
NO_OP = PROJECT_ROOT / "tests/integration/scripts/tests/code/fixtures/run/noop.sh"
SHORT_LIMITS = {"test_timeout_ms": 2000, "suite_timeout_s": 6}
DEADLINE_S = 60


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestJavascriptSuite(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for name in SCRIPT, LEDGER_LIB:
            copy = self.root / name
            copy.parent.mkdir(parents=True)
            shutil.copy(PROJECT_ROOT / name, copy)
        installer = self.root / "scripts" / "install" / "node.sh"
        installer.parent.mkdir()
        installer.symlink_to(NO_OP)
        (self.root / "roles").mkdir()
        self.suite = self.root / "tests" / "unit" / "javascript"
        self.suite.mkdir(parents=True)

    def shorten_limits(self) -> None:
        script = self.root / SCRIPT
        text = read_text(str(PROJECT_ROOT / SCRIPT))
        for name, value in SHORT_LIMITS.items():
            text, count = re.subn(rf"(?m)^{name}=\d+$", f"{name}={value}", text)
            self.assertEqual(count, 1, f"{SCRIPT} sets no {name}")
        script.write_text(text)

    def run_suite(self, fixture: str) -> subprocess.CompletedProcess[str]:
        """Run the script over a suite that holds one test file.

        Args:
            fixture: name of the fixture without its suffix.

        Returns:
            The finished process.
        """
        shutil.copy(FIXTURES / f"{fixture}.js", self.suite / f"{fixture}.test.js")
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("INFINITO_") and key not in ("BASH_ENV", "PWD")
        } | {
            "INFINITO_RUNNING_ON_ACT": "false",
            "INFINITO_RUNNING_ON_GITHUB": "true",
            "INFINITO_TEST_LEDGER": "false",
            "INFINITO_TEST_TYPE": "unit-javascript",  # nocheck: makefile-supplied
        }
        return subprocess.run(
            ["bash", str(self.root / SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=DEADLINE_S,
            check=False,
        )

    def test_a_file_that_never_ends_stops_the_suite_red_and_is_named(self) -> None:
        self.shorten_limits()
        for fixture in "never_resolves", "busy_loop", "open_timer":
            with self.subTest(fixture=fixture):
                for leftover in self.suite.iterdir():
                    leftover.unlink()
                done = self.run_suite(fixture)
                self.assertIn(done.returncode, (1, 124), done.stdout + done.stderr)
                self.assertRegex(done.stdout, rf"(?m)^[⚠✖] \S*/{fixture}\.test\.js ")
                self.assertRegex(
                    done.stdout + done.stderr,
                    "test timed out after 2000ms|timeout: sending signal TERM",
                )

    def test_a_test_that_never_ends_fails_at_its_own_limit(self) -> None:
        self.shorten_limits()
        done = self.run_suite("never_resolves")
        self.assertRegex(
            done.stdout,
            r"(?m)^✖ (waits for ever|\S*/never_resolves\.test\.js) \((1999|[2-7]\d{3})\.",
        )

    def test_a_suite_that_finishes_stays_green(self) -> None:
        done = self.run_suite("finishes")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
