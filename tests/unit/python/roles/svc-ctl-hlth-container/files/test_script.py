import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

ROLE_FILES = PROJECT_ROOT / "roles/svc-ctl-hlth-container/files"

FAKE_CONTAINER = """#!/bin/sh
case "$1" in
    ps)
        [ "$3" = "health=unhealthy" ] && printf 'app1-web-1\\ndb-1\\n'
        ;;
    info)
        echo inactive
        ;;
    inspect)
        case "$4" in
            app1-*) echo app1 ;;
            db-*) echo db ;;
        esac
        ;;
    logs)
        echo "log of $4"
        ;;
esac
exit 0
"""


class TestSkippedStacks(unittest.TestCase):
    def setUp(self) -> None:
        self.work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.work)
        shutil.copy(ROLE_FILES / "shell/script.sh", self.work / "script.sh")
        shutil.copy(ROLE_FILES / "python/redact.py", self.work / "redact.py")
        (self.work / "redaction.json").write_text(
            json.dumps({"replacement": "***", "rules": []})
        )
        bin_dir = self.work / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "container"
        fake.write_text(FAKE_CONTAINER)
        fake.chmod(0o755)
        path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
        self.env = {**os.environ, "PATH": path}

    def _run(self, *skipped: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["sh", str(self.work / "script.sh"), *skipped],
            capture_output=True,
            text=True,
            env=self.env,
            check=False,
        )

    def test_without_skips_every_unhealthy_container_is_reported(self) -> None:
        result = self._run()
        self.assertEqual(result.returncode, 1)
        self.assertIn("app1-web-1 (unhealthy)", result.stdout)
        self.assertIn("db-1 (unhealthy)", result.stdout)

    def test_a_skipped_stack_drops_exactly_its_containers(self) -> None:
        result = self._run("app1")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("app1-web-1", result.stdout)
        self.assertIn("db-1 (unhealthy)", result.stdout)

    def test_skipping_every_failing_stack_reports_healthy(self) -> None:
        result = self._run("app1", "db")
        self.assertEqual(result.returncode, 0)
        self.assertIn("All docker containers are healthy", result.stdout)


if __name__ == "__main__":
    unittest.main()
