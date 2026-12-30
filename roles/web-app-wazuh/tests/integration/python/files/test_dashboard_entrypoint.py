from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-wazuh/files/shell/dashboard-entrypoint.sh"
INDEXER_ENTRY = "opensearch.password"
API_ENTRY = "wazuh_core.hosts.default.password"
INSTALL_STUB = """#!/usr/bin/env bash
if [ "$1" = -d ]; then mkdir -p "${@: -1}"; else cp "${@: -2}"; fi
"""
KEYSTORE_STUB = """#!/usr/bin/env bash
if [ -f "${OSD_PATH_CONF}/opensearch_dashboards.keystore" ]; then
  mkdir -p "${KEYS}"
  cat >"${KEYS}/${@: -1}"
fi
"""
IMAGE_STUB = f"""#!/usr/bin/env bash
mkdir -p "${{KEYS}}"
[ -e "${{KEYS}}/{INDEXER_ENTRY}" ] || printf %s "${{WAZUH_INDEXER_KIBANASERVER_PASSWORD}}" >"${{KEYS}}/{INDEXER_ENTRY}"
[ -e "${{KEYS}}/{API_ENTRY}" ] || printf %s "${{WAZUH_MANAGER_WUI_PASSWORD}}" >"${{KEYS}}/{API_ENTRY}"
touch "${{CONFIG}}/opensearch_dashboards.keystore"
echo "started $*"
"""


class TestTheDashboardKeystoreFollowsTheInventory(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.keys = self.root / "keys"
        self.config = self.root / "dashboard" / "config"
        self.config.mkdir(parents=True)
        self.source = self.root / "mounted"
        self.source.write_text("mounted")
        self._stub(self.root / "bin" / "install", INSTALL_STUB)
        self._stub(
            self.root / "dashboard" / "bin" / "opensearch-dashboards-keystore",
            KEYSTORE_STUB,
        )
        self._stub(self.root / "entrypoint.sh", IMAGE_STUB)
        self.script = self.root / "dashboard-entrypoint.sh"
        self.script.write_text(
            read_text(str(SCRIPT))
            .replace("/usr/share/wazuh-dashboard", str(self.root / "dashboard"))
            .replace("exec /entrypoint.sh", f"exec {self.root / 'entrypoint.sh'}")
        )

    def _stub(self, path: Path, body: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        path.chmod(0o755)

    def _start(self, *, indexer: str, api: str) -> dict[str, str]:
        """
        Args:
            indexer: the kibanaserver password the inventory holds.
            api: the Server API password the inventory holds.

        Returns:
            The passwords the keystore holds once the image's own entrypoint ran.
        """
        done = subprocess.run(
            ["bash", str(self.script), "opensearch-dashboards"],
            env={
                "PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "KEYS": str(self.keys),
                "CONFIG": str(self.config),
                "WAZUH_DASHBOARD_CONFIG_SOURCE": str(self.source),
                "WAZUH_DASHBOARD_ROOT_CA": str(self.source),
                "WAZUH_DASHBOARD_CERT_SOURCE": str(self.source),
                "WAZUH_DASHBOARD_KEY_SOURCE": str(self.source),
                "WAZUH_INDEXER_KIBANASERVER_PASSWORD": indexer,
                "WAZUH_MANAGER_WUI_PASSWORD": api,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual("started opensearch-dashboards\n", done.stdout, done.stderr)
        return {
            path.name: path.read_text()  # nocheck: cache-read tempdir fixture
            for path in self.keys.iterdir()
        }

    def test_a_rotated_password_replaces_the_stored_one(self) -> None:
        self._start(indexer="indexer-1", api="api-1")
        self.assertEqual(
            {INDEXER_ENTRY: "indexer-2", API_ENTRY: "api-2"},
            self._start(indexer="indexer-2", api="api-2"),
        )


if __name__ == "__main__":
    unittest.main()
