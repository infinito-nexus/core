from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/svc-cache-package/files/shell/cert-gen.sh"
FIXTURES = Path(__file__).parent / "fixtures"
CONTAINER_FOLDER = re.compile(r"(?<![\w.}/])/(ca|certs)\b")
PYPI = "pypi.org"
NPM = "registry.npmjs.org"
IMAGE_TOOLS = ("bash", "chmod", "grep", "ln", "mkdir", "mktemp")
KEY_USAGE = ("-addext", "keyUsage=critical,keyCertSign,cRLSign")
REQUEST_CONFIG = "[req]\ndistinguished_name = name\n[name]\n"


class TestCertGen(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        source = read_text(str(SCRIPT))
        for literal in ("/ca/", "/certs/"):
            self.assertIn(literal, source)
        self.script = self.root / "cert-gen.sh"
        self.script.write_text(CONTAINER_FOLDER.sub(rf"{self.root}/\1", source))
        self.ca = self.root / "ca" / "ca.crt"
        self.ca_key = self.root / "ca" / "ca.key"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.openssl = shutil.which("openssl")
        self.config = self.root / "request.cnf"
        self.config.write_text(REQUEST_CONFIG)
        self.env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "STUB_OPENSSL": self.openssl,
            "TMPDIR": str(self.root),
        }

    def leaf(self, host: str) -> Path:
        return self.root / "certs" / f"{host}.crt"

    def generate(self, *hosts: str) -> subprocess.CompletedProcess:
        """
        Args:
            hosts: the names to issue for, none to leave the variable unset.
        """
        if not (self.bin / "openssl").exists():
            (self.bin / "openssl").symlink_to(FIXTURES / "openssl.sh")
        return self.run_script(
            **({"INFINITO_CACHE_TLS_HOSTS": " ".join(hosts)} if hosts else {})
        )

    def run_script(self, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [shutil.which("sh"), str(self.script)],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def issued(self, *hosts: str) -> None:
        done = self.generate(*hosts)
        self.assertEqual(done.returncode, 0, done.stderr)

    def make(self, *args: str | Path) -> None:
        subprocess.run([self.openssl, *map(str, args)], check=True, capture_output=True)

    def ask(self, *args: str | Path) -> str:
        done = subprocess.run(
            [self.openssl, *map(str, args)],
            capture_output=True,
            text=True,
            check=False,
        )
        return done.stdout + done.stderr

    def assert_serves(self, host: str) -> None:
        """
        Args:
            host: the name a client asks for; its certificate must chain to the
                CA, be a server certificate that lists the name, and fit its key.
        """
        crt = self.leaf(host)
        self.assertIn(
            ": OK",
            self.ask("verify", "-purpose", "sslserver", "-CAfile", self.ca, crt),
        )
        names = self.ask("x509", "-in", crt, "-noout", "-ext", "subjectAltName")
        self.assertIn(f"DNS:{host}", names, "clients ignore the common name")
        self.assertEqual(
            self.ask("x509", "-in", crt, "-noout", "-pubkey"),
            self.ask("pkey", "-in", crt.with_suffix(".key"), "-pubout"),
        )

    def replace_ca(self, days: int, *extensions: str) -> None:
        """Put a CA in place that signs with a key of its own.

        Args:
            days: how long it stays valid.
            extensions: further ``openssl req`` options for its extensions.
        """
        self.make(
            *("req", "-x509", "-nodes", "-newkey", "ec"),
            *("-pkeyopt", "ec_paramgen_curve:P-256", "-days", str(days)),
            *("-config", self.config, "-subj", "/CN=earlier CA"),
            *("-addext", "basicConstraints=critical,CA:TRUE", *extensions),
            *("-keyout", self.ca_key, "-out", self.ca),
        )

    def files(self) -> dict[str, bytes]:
        """Returns:
        Every certificate and key by its path; the serial counter of the CA is neither.
        """
        return {
            str(
                path.relative_to(self.root)
            ): path.read_bytes()  # nocheck: cache-read tempdir
            for folder in ("ca", "certs")
            for path in (self.root / folder).iterdir()
            if path.suffix in (".crt", ".key")
        }

    def changed_since(self, before: dict[str, bytes]) -> list[str]:
        now = self.files()
        return [name for name in before if now.get(name) != before[name]]

    def test_every_host_gets_a_certificate_clients_accept_for_its_name(self) -> None:
        self.issued(PYPI, NPM)
        for host in (PYPI, NPM):
            with self.subTest(host=host):
                self.assert_serves(host)

    def test_a_second_run_changes_no_file_and_reports_no_change(self) -> None:
        self.issued(PYPI, NPM)
        before = self.files()
        done = self.generate(PYPI, NPM)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.changed_since(before), [])
        self.assertNotIn(
            "Generating", done.stderr, "the deploy reads that word as a change"
        )

    def test_a_further_host_gets_its_certificate_and_the_others_keep_theirs(
        self,
    ) -> None:
        self.issued(PYPI)
        before = self.files()
        self.issued(PYPI, NPM)
        self.assert_serves(NPM)
        self.assertEqual(self.changed_since(before), [])

    def test_a_sound_ca_from_an_earlier_run_is_kept_and_its_hosts_reissued(
        self,
    ) -> None:
        self.issued(PYPI)
        self.replace_ca(3650, *KEY_USAGE)
        restored = self.files()
        self.issued(PYPI)
        self.assertNotIn("ca/ca.crt", self.changed_since(restored))
        self.assert_serves(PYPI)

    def test_a_ca_openssl_3_rejects_is_replaced_together_with_its_hosts(
        self,
    ) -> None:
        self.issued(PYPI)
        self.replace_ca(3650)
        rejected = self.files()
        self.issued(PYPI)
        self.assertIn("ca/ca.crt", self.changed_since(rejected))
        self.assertIn(
            "Certificate Sign", self.ask("x509", "-in", self.ca, "-noout", "-text")
        )
        self.assert_serves(PYPI)

    def test_a_ca_in_its_last_month_is_replaced(self) -> None:
        self.issued(PYPI)
        self.replace_ca(20, *KEY_USAGE)
        ending = self.files()
        self.issued(PYPI)
        self.assertIn("ca/ca.crt", self.changed_since(ending))
        self.assert_serves(PYPI)

    def test_a_ca_without_its_key_is_replaced(self) -> None:
        self.issued(PYPI)
        self.ca_key.unlink()
        self.issued(PYPI, NPM)
        self.assert_serves(NPM)

    def test_a_host_certificate_in_its_last_month_is_renewed_under_the_same_ca(
        self,
    ) -> None:
        self.issued(PYPI)
        crt = self.leaf(PYPI)
        request = self.root / "request.csr"
        self.make(
            *("req", "-new", "-config", self.config, "-subj", f"/CN={PYPI}"),
            *("-key", crt.with_suffix(".key"), "-out", request),
        )
        self.make(
            *("x509", "-req", "-in", request, "-CA", self.ca, "-CAkey", self.ca_key),
            *("-CAcreateserial", "-days", "20", "-out", crt),
        )
        ending = self.files()
        self.issued(PYPI)
        changed = self.changed_since(ending)
        self.assertIn(f"certs/{PYPI}.crt", changed)
        self.assertNotIn("ca/ca.crt", changed)
        self.assert_serves(PYPI)

    def test_a_host_certificate_without_its_key_is_issued_again(self) -> None:
        self.issued(PYPI)
        self.leaf(PYPI).with_suffix(".key").write_text("")
        self.issued(PYPI)
        self.assert_serves(PYPI)

    def test_only_the_owner_reaches_the_ca_folder(self) -> None:
        self.issued(PYPI)
        self.assertEqual(
            oct(self.ca.parent.stat().st_mode & 0o777),
            "0o700",
            "whoever reads the CA key can pose as any package host",
        )

    def test_an_image_without_openssl_installs_it_first(self) -> None:
        packages = self.root / "packages"
        packages.mkdir()
        (packages / "openssl").symlink_to(FIXTURES / "openssl.sh")
        (self.bin / "apk").symlink_to(FIXTURES / "apk.sh")
        (self.bin / "rm").symlink_to(FIXTURES / "noop.sh")
        for tool in IMAGE_TOOLS:
            (self.bin / tool).symlink_to(shutil.which(tool))
        done = self.run_script(
            PATH=str(self.bin),
            STUB_PACKAGES=str(packages),
            INFINITO_CACHE_TLS_HOSTS=PYPI,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assert_serves(PYPI)

    def test_without_any_host_name_no_ca_is_minted(self) -> None:
        done = self.generate()
        self.assertNotEqual(done.returncode, 0, "a cache without any host passed")
        self.assertFalse(self.ca.parent.exists())


if __name__ == "__main__":
    unittest.main()
