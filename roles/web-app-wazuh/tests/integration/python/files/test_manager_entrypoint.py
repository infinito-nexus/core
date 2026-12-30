from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-wazuh/files/shell/manager-entrypoint.sh"
KEYSTORE_STUB = """#!/usr/bin/env bash
echo "keystore $*: $(cat)" >>"${LOG}"
"""
IMAGE_STUB = """#!/usr/bin/env bash
echo "image entrypoint $*" >>"${LOG}"
"""


class TestTheManagerKeystoreFollowsTheInventory(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.manager = self.root / "manager"
        self._stub(
            self.manager / "bin" / "wazuh-manager-keystore",
            KEYSTORE_STUB,
        )
        self._stub(self.root / "entrypoint.sh", IMAGE_STUB)
        self.script = self.root / "manager-entrypoint.sh"
        self.script.write_text(
            read_text(str(SCRIPT))
            .replace("/var/wazuh-manager", str(self.manager))
            .replace("exec /entrypoint.sh", f"exec {self.root / 'entrypoint.sh'}")
        )

    def _stub(self, path: Path, body: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        path.chmod(0o755)

    def _start(self, env: dict[str, str]) -> list[str]:
        """
        Args:
            env: what the container adds to the environment.

        Returns:
            The calls of the keystore tool and of the image's own entrypoint.
        """
        log = self.root / "log"
        subprocess.run(
            ["bash", str(self.script), "start"],
            env={"PATH": os.environ["PATH"], "LOG": str(log), **env},
            capture_output=True,
            check=True,
        )
        return log.read_text().splitlines()  # nocheck: cache-read tempdir fixture

    def test_an_existing_store_takes_the_password_before_the_image_starts(self) -> None:
        (self.manager / "queue" / "keystore").mkdir(parents=True)
        self.assertEqual(
            [
                "keystore -f indexer -k password: indexer-2",
                "image entrypoint start",
            ],
            self._start({"WAZUH_INDEXER_MANAGER_PASSWORD": "indexer-2"}),
        )

    def test_the_first_start_leaves_the_store_to_the_image(self) -> None:
        self.assertEqual(
            ["image entrypoint start"],
            self._start({"WAZUH_INDEXER_MANAGER_PASSWORD": "indexer-1"}),
        )

    def test_a_store_without_a_password_stays_as_it_is(self) -> None:
        (self.manager / "queue" / "keystore").mkdir(parents=True)
        self.assertEqual(["image entrypoint start"], self._start({}))


if __name__ == "__main__":
    unittest.main()
