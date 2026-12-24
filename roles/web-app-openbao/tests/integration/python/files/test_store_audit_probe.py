from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"
FAKE_BAO = Path(__file__).parent / "fixtures" / "bao_store_audit.sh"


class TestTheProbeScript(unittest.TestCase):
    def run_probe(
        self, refuse: str
    ) -> tuple[subprocess.CompletedProcess[str], str, str]:
        """
        Args:
            refuse: the start of the ``bao`` arguments answered with a 403.

        Returns:
            The finished script, one ``<token>|<arguments>`` line per ``bao``
            call, and what the login read from its stdin.
        """
        script = ROLE_DIR / "files/shell/store-audit-probe.sh"
        with tempfile.TemporaryDirectory() as scratch:
            Path(scratch, "bao").symlink_to(FAKE_BAO)
            calls = Path(scratch, "calls")
            stdin = Path(scratch, "stdin")
            completed = subprocess.run(
                ["sh", str(script), "store", "tenant"],
                capture_output=True,
                check=False,
                env={
                    **os.environ,
                    "PATH": f"{scratch}{os.pathsep}{os.environ['PATH']}",
                    "BAO_FAKE_CALLS": str(calls),
                    "BAO_FAKE_REFUSE": refuse,
                    "BAO_FAKE_STDIN": str(stdin),
                },
                text=True,
                timeout=30,
            )
            return (
                completed,
                calls.read_text(encoding="utf-8"),  # nocheck: cache-read tempdir
                stdin.read_text(encoding="utf-8"),  # nocheck: cache-read tempdir
            )

    def test_the_probe_writes_erases_and_prints_path_and_value(self) -> None:
        completed, calls, _ = self.run_probe(refuse="")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        path, value = completed.stdout.split()
        self.assertTrue(path.startswith("ws-audit-probe/"))
        self.assertIn(f"store-token|kv put -mount=tenant {path} value={value}", calls)
        self.assertIn(f"store-token|kv metadata delete -mount=tenant {path}", calls)
        self.assertIn("secret_id_accessor=acc-1", calls)

    def test_the_deploy_token_revokes_the_store_token_the_store_policy_cannot(
        self,
    ) -> None:
        completed, calls, _ = self.run_probe(refuse="")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        revokes = [line for line in calls.splitlines() if "token revoke" in line]
        self.assertEqual(revokes, ["|token revoke -accessor tok-acc-1"])

    def test_the_secret_id_reaches_the_login_on_stdin_only(self) -> None:
        completed, calls, stdin = self.run_probe(refuse="")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(stdin.strip(), "sid-1")
        self.assertNotIn("sid-1", calls)
        self.assertNotIn("sid-1", completed.stdout + completed.stderr)

    def test_a_refused_write_still_destroys_the_secret_id(self) -> None:
        completed, calls, _ = self.run_probe("kv put")
        self.assertNotEqual(completed.returncode, 0, completed.stdout)
        self.assertEqual(completed.stdout, "")
        self.assertIn("role/store/secret-id-accessor/destroy", calls)

    def test_a_refused_erasure_fails_the_probe(self) -> None:
        completed, _, _ = self.run_probe("kv metadata delete")
        self.assertNotEqual(
            completed.returncode, 0, "the probe secret is left and nobody hears of it"
        )
        self.assertEqual(completed.stdout, "")


if __name__ == "__main__":
    unittest.main()
