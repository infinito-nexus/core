"""``resolve/db/client.sh`` runs the client of the engine's own image on the engine network."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT / "roles/sys-svc-compose/files/shell/resolve/db/client.sh"
).as_posix()
STUB = (
    PROJECT_ROOT
    / "roles/sys-svc-compose/tests/integration/python/files/fixtures"
    / "service/run_container_stub.sh"
)


class TestDbClient(unittest.TestCase):
    def setUp(self) -> None:
        self.bin = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.bin, True)
        shutil.copy(STUB, self.bin / "container")

    def _run(self, *args: str, rc: int) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", SCRIPT, *args],
            env={
                **os.environ,
                "PATH": f"{self.bin}:{os.environ['PATH']}",
                "CLIENT_RC": str(rc),
                "PGPASSWORD": "not-on-the-command-line",
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def test_the_client_runs_in_the_engine_image_with_its_arguments(self) -> None:
        result = self._run("pg", "pg", "net", "psql", "-c", "select 1", rc=0)
        self.assertEqual(result.returncode, 0, result.stderr)
        words = result.stdout.splitlines()
        self.assertEqual(words[-3:], ["image:pg", "-c", "select 1"])
        self.assertEqual(words[words.index("--network") + 1], "net")
        self.assertEqual(words[words.index("--entrypoint") + 1], "psql")

    def test_the_password_is_passed_by_name_only(self) -> None:
        result = self._run("pg", "pg", "net", "psql", rc=0)
        self.assertIn("PGPASSWORD", result.stdout.splitlines())
        self.assertNotIn("not-on-the-command-line", result.stdout)

    def test_the_exit_code_of_the_client_comes_back(self) -> None:
        self.assertEqual(self._run("pg", "pg", "net", "psql", rc=3).returncode, 3)

    def test_a_stack_without_an_instance_is_refused(self) -> None:
        result = self._run("pg", "mariadb", "net", "mariadb", rc=0)
        self.assertEqual((result.returncode, result.stdout), (65, ""))

    def test_a_missing_argument_is_refused(self) -> None:
        self.assertEqual(self._run("pg", "pg", "net", rc=0).returncode, 64)


if __name__ == "__main__":
    unittest.main()
