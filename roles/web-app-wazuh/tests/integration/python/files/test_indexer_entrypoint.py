from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-wazuh/files/shell/indexer-entrypoint.sh"
FIXTURES = Path(__file__).parent / "fixtures"
JDK = "/usr/share/wazuh-indexer/jdk"
STOCK = "/entrypoint.sh"
PUBLIC = "public-roots PUBLIC"
PLATFORM = "infinito.example PLATFORM"


class TestIndexerEntrypoint(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        jdk = self.root / "jdk"
        (jdk / "bin").mkdir(parents=True)
        (jdk / "bin/keytool").symlink_to(FIXTURES / "keytool.sh")
        truststore = jdk / "lib/security/cacerts"
        truststore.parent.mkdir(parents=True)
        truststore.write_text(f"{PUBLIC}\n")
        source = read_text(str(SCRIPT))
        for literal in (JDK, STOCK):
            self.assertIn(literal, source)
        self.script = self.root / "indexer-entrypoint.sh"
        self.script.write_text(
            source.replace(STOCK, str(FIXTURES / "entrypoint.sh")).replace(
                JDK, str(jdk)
            )
        )
        self.ca = self.root / "root-ca.crt"
        self.ca.write_text("PLATFORM\n")
        self.env = {
            "PATH": os.environ["PATH"],
            "STUB_TRUSTSTORE": str(truststore),
        }
        self.trust = {
            "CA_TRUST_CERT": str(self.ca),
            "CA_TRUST_NAME": "infinito.example",
        }

    def start(self, *args: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.script), *args],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def started(self, *args: str, **env: str) -> list[str]:
        done = self.start(*args, **env)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def test_the_indexer_starts_with_the_platform_ca_in_its_truststore(self) -> None:
        self.assertEqual(
            self.started("opensearchwrapper", **self.trust),
            ["argument opensearchwrapper", PUBLIC, PLATFORM],
        )

    def test_a_restart_does_not_import_the_ca_again(self) -> None:
        self.started("opensearchwrapper", **self.trust)
        self.assertEqual(
            self.started("opensearchwrapper", **self.trust)[1:], [PUBLIC, PLATFORM]
        )

    def test_without_a_platform_ca_the_indexer_starts_on_the_stock_truststore(
        self,
    ) -> None:
        absent = {**self.trust, "CA_TRUST_CERT": str(self.root / "absent.crt")}
        for env in ({}, absent):
            with self.subTest(env=env):
                self.assertEqual(self.started("opensearchwrapper", **env)[1:], [PUBLIC])

    def test_an_argument_with_a_space_reaches_the_indexer_in_one_piece(self) -> None:
        self.assertEqual(
            self.started("opensearchwrapper", "-Enode.name=node one")[:2],
            ["argument opensearchwrapper", "argument -Enode.name=node one"],
        )

    def test_a_ca_without_a_name_stops_the_start(self) -> None:
        done = self.start("opensearchwrapper", CA_TRUST_CERT=str(self.ca))
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("CA_TRUST_NAME", done.stderr)
        self.assertEqual(done.stdout, "")


if __name__ == "__main__":
    unittest.main()
