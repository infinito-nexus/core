# covers: roles/web-app-wazuh/files/shell/indexer-entrypoint.sh
from __future__ import annotations

import grp
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-wazuh/files/shell/indexer-entrypoint.sh"
ACCOUNT, PASSWORD = "infinito-mail", "Canary-Value-1"
KEYSTORE_STUB = """#!/usr/bin/env bash
STORE="${OPENSEARCH_PATH_CONF}/opensearch.keystore"
if [ "$1" = create ]; then : >"$STORE"; else printf '%s=%s\\n' "${@: -1}" "$(cat)" >>"$STORE"; fi
"""
IMAGE_STUB = """#!/usr/bin/env bash
echo "started $* ${WAZUH_MAIL_PASSWORD:-} ${OPENSEARCH_PATH_CONF:-}"
"""


class TestTheIndexerHoldsThePasswordOfTheMailServer(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "indexer"
        (self.home / "config").mkdir(parents=True)
        for name in ("jvm.options", "log4j2.properties"):
            (self.home / "config" / name).touch()
        self.stored = self.home / "config/opensearch.keystore"
        self._stub(self.home / "bin/opensearch-keystore", KEYSTORE_STUB)
        self._stub(self.root / "entrypoint.sh", IMAGE_STUB)
        self.script = self.root / "indexer-entrypoint.sh"
        self.script.write_text(
            read_text(str(SCRIPT)).replace(
                "exec /entrypoint.sh", f"exec {self.root / 'entrypoint.sh'}"
            )
        )

    def _stub(self, path: Path, body: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        path.chmod(0o755)

    def _start(self, **given: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.script), "opensearch"],
            env={
                "PATH": os.environ["PATH"],
                "TMPDIR": str(self.root),
                "INSTALL_DIR": str(self.home),
                "GROUP": grp.getgrgid(os.getegid()).gr_name,
                **given,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def _held(self) -> set[str]:
        with self.stored.open(encoding="utf-8") as file:
            return set(file.read().split())

    def test_each_start_stores_what_the_inventory_says(self) -> None:
        setting = f"opensearch.notifications.core.email.{ACCOUNT}"
        for password in (PASSWORD, "rotated"):
            done = self._start(
                WAZUH_MAIL_ACCOUNT=ACCOUNT,
                WAZUH_MAIL_USERNAME="wazuh",
                WAZUH_MAIL_PASSWORD=password,
            )
            self.assertEqual("started opensearch", done.stdout.strip(), done.stderr)
            self.assertEqual(
                {f"{setting}.username=wazuh", f"{setting}.password={password}"},
                self._held(),
            )
            self.assertEqual(0, self.stored.stat().st_mode & 0o007)

    def test_a_server_without_an_account_needs_no_password(self) -> None:
        self.assertEqual("started opensearch", self._start().stdout.strip())
        self.assertFalse(self.stored.exists())

    def test_a_missing_password_stops_the_start(self) -> None:
        done = self._start(WAZUH_MAIL_ACCOUNT=ACCOUNT, WAZUH_MAIL_USERNAME="wazuh")
        self.assertNotEqual(0, done.returncode)
        self.assertNotIn("started", done.stdout)


if __name__ == "__main__":
    unittest.main()
