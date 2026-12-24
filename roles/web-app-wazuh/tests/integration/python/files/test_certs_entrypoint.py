from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-wazuh/files/shell/certs-entrypoint.sh"
FIXTURES = Path(__file__).parent / "fixtures"
TOPOLOGY = "/config/certs.yml"
CERTIFICATES = '"/certificates"'
NODES = """nodes:
  indexer:
    - name: wazuh-indexer
      ip: wazuh-indexer
  server:
    - name: wazuh-manager
      ip: wazuh-manager
"""
INDEXER = "1000:1001"
MANAGER = "999:998"
SETTINGS = {
    "CERT_TOOL_VERSION": "4.14",
    "WAZUH_MANAGER_NODE": "wazuh-manager",
    "WAZUH_INDEXER_UID": "1000",
    "WAZUH_INDEXER_GID": "1001",
    "WAZUH_MANAGER_UID": "999",
    "WAZUH_MANAGER_GID": "998",
}


class TestCertsEntrypoint(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.certificates = root / "certificates"
        self.owners = root / "owners"
        self.scratch = root / "scratch"
        tools = root / "bin"
        for folder in (self.certificates, self.owners, self.scratch, tools):
            folder.mkdir()
        (root / "certs.yml").write_text(NODES)
        source = read_text(str(SCRIPT))
        for literal in (TOPOLOGY, CERTIFICATES):
            self.assertIn(literal, source)
        self.script = root / "certs-entrypoint.sh"
        self.script.write_text(
            source.replace(TOPOLOGY, str(root / "certs.yml")).replace(
                CERTIFICATES, f'"{self.certificates}"'
            )
        )
        for name in ("curl", "chown"):
            (tools / name).symlink_to(FIXTURES / f"{name}.sh")
        self.log = root / "downloads"
        self.log.touch()
        self.env = {
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "TMPDIR": str(self.scratch),
            "STUB_LOG": str(self.log),
            "STUB_OWNERS": str(self.owners),
            "STUB_TOOL": str(FIXTURES / "wazuh-certs-tool.sh"),
            "STUB_STATUS": "0",
            "STUB_TOOL_STATUS": "0",
        }

    def start(self, env: dict[str, str]) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.script)],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def generate(self, **env: str) -> None:
        done = self.start({**SETTINGS, **env})
        self.assertEqual(done.returncode, 0, done.stderr)

    def written(self, folder: Path) -> dict[str, str]:
        return {
            path.name: path.read_text()  # nocheck: cache-read tempdir
            for path in folder.iterdir()
        }

    def downloads(self) -> list[str]:
        return self.log.read_text().splitlines()  # nocheck: cache-read tempdir

    def test_a_container_owns_every_file_it_mounts(self) -> None:
        self.generate()
        mounted = {
            "root-ca.pem": INDEXER,
            "admin.pem": INDEXER,
            "admin-key.pem": INDEXER,
            "wazuh-indexer.pem": INDEXER,
            "wazuh-indexer-key.pem": INDEXER,
            "root-ca-manager.pem": MANAGER,
            "wazuh-manager.pem": MANAGER,
            "wazuh-manager-key.pem": MANAGER,
        }
        owners = self.written(self.owners)
        self.assertEqual({name: owners.get(name) for name in mounted}, mounted)

    def test_the_manager_trusts_the_ca_of_the_other_containers(self) -> None:
        self.generate()
        files = self.written(self.certificates)
        self.assertEqual(files["root-ca-manager.pem"], files["root-ca.pem"])

    def test_only_the_owner_reads_a_file(self) -> None:
        self.generate()
        modes = {oct(p.stat().st_mode & 0o777) for p in self.certificates.iterdir()}
        self.assertEqual(modes, {"0o400"})

    def test_certificates_in_use_survive_a_run_that_cannot_make_new_ones(
        self,
    ) -> None:
        for name in ("root-ca.pem", "wazuh-manager.pem"):
            (self.certificates / name).write_text("in use\n")
        in_use = self.written(self.certificates)
        for failure in ("STUB_STATUS", "STUB_TOOL_STATUS"):
            with self.subTest(failure=failure):
                done = self.start({**SETTINGS, failure: "22"})
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertEqual(self.written(self.certificates), in_use)

    def test_the_download_ignores_the_ca_that_the_platform_injects(self) -> None:
        self.generate(
            CURL_CA_BUNDLE="/etc/platform-ca.pem", SSL_CERT_FILE="/etc/platform-ca.pem"
        )
        self.assertEqual(
            self.downloads(),
            ["trusts []"],
            "packages.wazuh.com has a public certificate, the platform CA did not sign it",
        )

    def test_a_missing_setting_is_named_before_anything_is_downloaded(self) -> None:
        for missing in SETTINGS:
            with self.subTest(missing=missing):
                done = self.start({k: v for k, v in SETTINGS.items() if k != missing})
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertIn(missing, done.stderr)
                self.assertEqual(self.downloads(), [])

    def test_no_key_stays_in_the_temporary_folder(self) -> None:
        for status in ("0", "1"):
            with self.subTest(tool_status=status):
                self.start({**SETTINGS, "STUB_TOOL_STATUS": status})
                self.assertNotEqual(self.downloads(), [])
                left = list(self.scratch.rglob("*"))  # nocheck: project-walk tempdir
                self.assertEqual(left, [])


if __name__ == "__main__":
    unittest.main()
