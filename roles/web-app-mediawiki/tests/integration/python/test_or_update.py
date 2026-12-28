from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT / "roles" / "web-app-mediawiki" / "files" / "install" / "or_update.sh"
)

STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" | tr '\\n' ' ' >> "$STUB_CALLS"
printf '\\n' >> "$STUB_CALLS"
if [[ "$*" == *information_schema* ]]; then
    printf '%s' "$STUB_ANSWER"
    printf '%s' "$STUB_ERROR" >&2
    exit "$STUB_STATUS"
fi
"""


class TestMediawikiOrUpdate(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        stub = base / "container"
        stub.write_text(STUB)
        stub.chmod(0o755)
        self.calls = base / "calls"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _recorded(self) -> list[str]:
        return self.calls.read_text().splitlines()  # nocheck: cache-read - tempdir

    def _run(self, answer: str, status: int, error: str) -> subprocess.CompletedProcess:
        env = {
            "PATH": f"{self._tmp.name}{os.pathsep}{os.environ['PATH']}",
            "STUB_CALLS": str(self.calls),
            "STUB_ANSWER": answer,
            "STUB_STATUS": str(status),
            "STUB_ERROR": error,
        }
        for name in (
            "CUSTOM_IMAGE",
            "LOCALSETTINGS_HOST_PATH",
            "LOCALSETTINGS_CONTAINER_PATH",
            "LOCAL_MOUNT_DIR",
            "LOCAL_PATH",
            "VOLUME_IMAGES",
            "VOLUME_EXTENSIONS",
        ):
            env[f"MW_{name}"] = name.lower()
        return subprocess.run(
            [
                "bash",
                str(SCRIPT),
                "network",
                "registry.test/mariadb",
                "1.2",
                "database",
                "3306",
                "user",
                "name",
                "www-data",
                "mediawiki",
                "1.0",
                "/html",
                "https://wiki.test/",
                "Wiki",
                "admin",
            ],
            env=env,
            input="database-secret\nadmin-secret\n",
            capture_output=True,
            text=True,
            check=False,
        )

    def test_zero_tables_installs_then_updates(self) -> None:
        result = self._run("0\n", 0, "")
        self.assertEqual(result.returncode, 0, result.stderr)
        query, install, update = self._recorded()
        self.assertIn("registry.test/mariadb:1.2 mariadb ", query)
        self.assertIn("run.php install", install)
        self.assertIn("run.php update", update)
        self.assertNotIn("secret", query + install + update)

    def test_existing_tables_only_update(self) -> None:
        result = self._run("57\n", 0, "")
        self.assertEqual(result.returncode, 0, result.stderr)
        _query, update = self._recorded()
        self.assertIn("run.php update", update)

    def test_failed_query_stops_with_its_error(self) -> None:
        result = self._run("", 1, "ERROR 2005 unknown host")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERROR 2005 unknown host", result.stderr)
        self.assertEqual(len(self._recorded()), 1)

    def test_answer_that_is_no_number_stops(self) -> None:
        for answer in ("", "Updating certificates\n0\n"):
            with self.subTest(answer=answer):
                self.calls.unlink(missing_ok=True)
                result = self._run(answer, 0, "")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(len(self._recorded()), 1)


if __name__ == "__main__":
    unittest.main()
