from __future__ import annotations

import hashlib
import os
import ssl
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-proxmox/files/shell/api-certificate.sh"
PVENODE = Path(__file__).parent / "fixtures" / "pvenode.sh"
SERVED = "/etc/pve/local/pveproxy-ssl.pem"
HOST = "pve.example.org"
ADDRESS = "192.0.2.10"
DAY = 86400


class TestApiCertificate(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.served = root / "pveproxy-ssl.pem"
        source = read_text(str(SCRIPT))
        self.assertIn(SERVED, source)
        self.script = source.replace(SERVED, str(self.served))
        self.scratch = root / "scratch"
        self.scratch.mkdir()
        tools = root / "bin"
        tools.mkdir()
        (tools / "pvenode").symlink_to(PVENODE)
        self.env = {
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "TMPDIR": str(self.scratch),
            "PROXMOX_API_SAN": f"DNS:{HOST}",
            "PROXMOX_API_CERT_DAYS": "825",
            "PROXMOX_API_CERT_RENEW_SECONDS": str(30 * DAY),
            "PROXMOX_API_RSA_BITS": "1024",
            "STUB_SERVED": str(self.served),
            "STUB_SET": "installs",
        }

    def deploy(self, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["sh", "-s"],
            input=self.script,
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def converge(self, **env: str) -> subprocess.CompletedProcess:
        done = self.deploy(**env)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def pem(self) -> str:
        return self.served.read_text()  # nocheck: cache-read tempdir

    def fingerprint(self) -> str:
        return hashlib.sha256(ssl.PEM_cert_to_DER_cert(self.pem())).hexdigest()

    def serve(self, names: str, days: int) -> str:
        """
        Args:
            names: subjectAltName of the certificate pveproxy serves already.
            days: how long it stays valid.

        Returns:
            Its fingerprint.
        """
        subprocess.run(
            [
                *("openssl", "req", "-x509", "-nodes", "-newkey", "ec"),
                *("-pkeyopt", "ec_paramgen_curve:P-256", "-subj", "/CN=earlier"),
                *("-addext", f"subjectAltName={names}", "-days", str(days)),
                *("-keyout", "/dev/null", "-out", str(self.served)),
            ],
            check=True,
            capture_output=True,
        )
        return self.fingerprint()

    def verify(self, *name: str) -> str:
        """
        Args:
            name: ``openssl verify`` option and value for the name a consumer dials.
        """
        done = subprocess.run(
            [
                *("openssl", "verify", "-purpose", "sslserver", *name),
                *("-CAfile", str(self.served), str(self.served)),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        return done.stdout + done.stderr

    def test_a_consumer_accepts_the_new_certificate_for_the_name_it_dials(self) -> None:
        for san, name in (
            (f"DNS:{HOST}", ("-verify_hostname", HOST)),
            (f"IP:{ADDRESS}", ("-verify_ip", ADDRESS)),
        ):
            with self.subTest(san=san):
                self.served.unlink(missing_ok=True)
                self.assertIn("[CHANGED]", self.converge(PROXMOX_API_SAN=san).stderr)
                self.assertIn(": OK", self.verify(*name))

    def test_the_reported_fingerprint_and_certificate_are_the_served_ones(
        self,
    ) -> None:
        fingerprint, certificate = self.converge().stdout.split("\n", 1)
        self.assertEqual(fingerprint, f"fingerprint={self.fingerprint()}")
        self.assertEqual(certificate, self.pem())

    def test_a_second_deploy_keeps_the_pinned_certificate(self) -> None:
        for san in (f"DNS:{HOST}", f"IP:{ADDRESS}"):
            with self.subTest(san=san):
                self.converge(PROXMOX_API_SAN=san)
                pinned = self.fingerprint()
                done = self.converge(PROXMOX_API_SAN=san)
                self.assertEqual(self.fingerprint(), pinned, done.stderr)
                self.assertNotIn("[CHANGED]", done.stderr)

    def test_a_certificate_that_lists_the_name_among_others_is_kept(self) -> None:
        pinned = self.serve(f"DNS:localhost,IP:127.0.0.1,DNS:{HOST}", 365)
        done = self.converge()
        self.assertEqual(self.fingerprint(), pinned, done.stderr)

    def test_a_certificate_for_a_similar_name_is_replaced(self) -> None:
        for similar in (f"{HOST}.lan", HOST.replace(".", "-", 1)):
            with self.subTest(similar=similar):
                self.serve(f"DNS:{similar}", 365)
                self.converge()
                self.assertIn(": OK", self.verify("-verify_hostname", HOST))

    def test_a_certificate_in_its_last_month_is_replaced(self) -> None:
        ending = self.serve(f"DNS:{HOST}", 20)
        done = self.converge()
        self.assertNotEqual(self.fingerprint(), ending, done.stderr)

    def test_a_listener_that_keeps_its_old_certificate_fails_the_deploy(self) -> None:
        self.serve("DNS:earlier.example.org", 365)
        done = self.deploy(STUB_SET="ignores")
        self.assertNotEqual(done.returncode, 0, done.stderr)
        self.assertIn("[FAIL]", done.stderr)
        self.assertEqual(done.stdout, "", "a consumer would pin what nobody serves")

    def test_the_private_key_does_not_stay_in_the_temporary_folder(self) -> None:
        for outcome in ("installs", "fails"):
            with self.subTest(outcome=outcome):
                self.served.unlink(missing_ok=True)
                self.deploy(STUB_SET=outcome)
                left = list(self.scratch.rglob("*"))  # nocheck: project-walk tempdir
                self.assertEqual(left, [])


if __name__ == "__main__":
    unittest.main()
