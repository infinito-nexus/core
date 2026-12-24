from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.utils.unprivileged import unprivileged
from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/sys-ca-selfsigned/files/shell/java-with-ca-trust.sh"
FIXTURES = Path(__file__).parent / "fixtures"
APPLICATION = FIXTURES / "application.sh"
KEYTOOL = FIXTURES / "keytool.sh"
IMAGE_JRE = "/opt/java/openjdk"
STORE_COPY = "/tmp/cacerts"
PUBLIC = "public PUBLIC-ROOT"
IMPORTED = "example.test ROOT-CA"


class TestJavaWithCaTrust(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        source = read_text(str(SCRIPT))
        for literal in (IMAGE_JRE, STORE_COPY):
            self.assertIn(literal, source)
        self.script = self.root / "java-with-ca-trust.sh"
        self.script.write_text(
            source.replace("/opt/", f"{self.root}/opt/").replace(
                STORE_COPY, str(self.root / "cacerts-copy")
            )
        )
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.ca = self.root / "root-ca.crt"
        self.ca.write_text("ROOT-CA\n")
        self.started = self.root / "started"
        self.log = self.root / "keytool.log"
        self.env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "CA_TRUST_CERT": str(self.ca),
            "CA_TRUST_NAME": "example.test",
            "STUB_LOG": str(self.log),
            "STUB_STARTED": str(self.started),
        }

    def jre(self, name: str, bare: bool) -> Path:
        """
        Args:
            name: where the JRE lies below the fake root.
            bare: whether the JRE ships without a keytool.

        Returns:
            The truststore of the new JRE.
        """
        store = self.root / name / "lib" / "security" / "cacerts"
        store.parent.mkdir(parents=True)
        store.write_text(f"{PUBLIC}\n")
        if not bare:
            (self.root / name / "bin").mkdir()
            (self.root / name / "bin" / "keytool").symlink_to(KEYTOOL)
        return store

    def start(self, *args: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [shutil.which("bash"), str(self.script), str(APPLICATION), *args],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def lines(self, path: Path) -> list[str]:
        return path.read_text().splitlines()  # nocheck: cache-read tempdir

    def test_a_restarted_container_starts_again_on_the_ca_it_imported_before(
        self,
    ) -> None:
        store = self.jre("jre", bare=False)
        for attempt in ("first start", "restart"):
            done = self.start(JAVA_HOME=str(self.root / "jre"))
            self.assertEqual(done.returncode, 0, f"{attempt}: {done.stderr}")
        self.assertEqual(self.lines(store), [PUBLIC, IMPORTED])

    def test_a_ca_that_cannot_be_imported_keeps_the_application_down(self) -> None:
        self.jre("jre", bare=False)
        self.ca.write_text("")
        done = self.start(JAVA_HOME=str(self.root / "jre"))
        self.assertFalse(
            self.started.exists(), "the JVM runs without the CA it was told to trust"
        )
        self.assertNotEqual(done.returncode, 0)

    def test_a_named_ca_that_is_not_mounted_starts_the_command_as_given(self) -> None:
        store = self.jre("jre", bare=False)
        self.ca.unlink()
        done = self.start("-c", "a b", "$HOME", JAVA_HOME=str(self.root / "jre"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.lines(self.started), ["", "-c", "a b", "$HOME"])
        self.assertEqual(self.lines(store), [PUBLIC])

    def test_the_command_keeps_its_arguments_behind_an_import(self) -> None:
        self.jre("jre", bare=False)
        self.start("-c", "a b", "$HOME", JAVA_HOME=str(self.root / "jre"))
        self.assertEqual(self.lines(self.started), ["", "-c", "a b", "$HOME"])

    def test_the_jre_the_image_runs_on_wins_over_another_installed_one(self) -> None:
        chosen = self.jre("jre", bare=False)
        other = self.jre("opt/jre", bare=False)
        self.start(JAVA_HOME=str(self.root / "jre"))
        self.assertEqual(self.lines(chosen), [PUBLIC, IMPORTED])
        self.assertEqual(self.lines(other), [PUBLIC])

    def test_an_image_without_java_home_gets_its_bundled_jre_patched(self) -> None:
        store = self.jre(IMAGE_JRE.lstrip("/"), bare=False)
        done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.lines(store), [PUBLIC, IMPORTED])

    def test_a_mounted_ca_without_any_truststore_keeps_the_application_down(
        self,
    ) -> None:
        done = self.start(JAVA_HOME=str(self.root / "absent"))
        self.assertFalse(self.started.exists(), "the JVM runs without the CA")
        self.assertNotEqual(done.returncode, 0)

    def test_a_jre_without_a_keytool_borrows_the_one_on_the_path(self) -> None:
        store = self.jre("jre", bare=True)
        (self.bin / "keytool").symlink_to(KEYTOOL)
        done = self.start(JAVA_HOME=str(self.root / "jre"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.lines(store), [PUBLIC, IMPORTED])
        self.assertEqual(set(self.lines(self.log)), {str(self.bin / "keytool")})

    def test_a_mounted_ca_without_any_keytool_keeps_the_application_down(
        self,
    ) -> None:
        self.jre("jre", bare=True)
        (self.bin / "bash").symlink_to(shutil.which("bash"))
        done = self.start(JAVA_HOME=str(self.root / "jre"), PATH=str(self.bin))
        self.assertFalse(self.started.exists(), "the JVM runs without the CA")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("keytool", done.stderr)

    @unprivileged
    def test_a_read_only_truststore_is_replaced_by_a_copy_the_jvm_is_told_about(
        self,
    ) -> None:
        store = self.jre("jre", bare=False)
        store.chmod(0o444)
        done = self.start(
            JAVA_HOME=str(self.root / "jre"), JAVA_TOOL_OPTIONS="-Xmx512m"
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        options = self.lines(self.started)[0].split()
        self.assertIn("-Xmx512m", options, "the options of the image got lost")
        copy = next(
            option.partition("=")[2]
            for option in options
            if option.startswith("-Djavax.net.ssl.trustStore=")
        )
        self.assertEqual(self.lines(Path(copy)), [PUBLIC, IMPORTED])
        self.assertEqual(self.lines(store), [PUBLIC])


if __name__ == "__main__":
    unittest.main()
