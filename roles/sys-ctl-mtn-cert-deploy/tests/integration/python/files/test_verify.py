from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-mtn-cert-deploy/files/shell/verify.sh"
OPENSSL_STUB = Path(__file__).parent / "fixtures" / "openssl.sh"
VERIFIED = "0 (ok)"


def _issue(folder: Path, name: str, days: int) -> None:
    """
    Args:
        folder: receives ``<name>.crt`` and ``<name>.key``.
        name: common name of the self-signed certificate.
        days: how long it stays valid.
    """
    subprocess.run(
        [
            *("openssl", "req", "-x509", "-nodes", "-newkey", "ec"),
            *("-pkeyopt", "ec_paramgen_curve:P-256", "-days", str(days)),
            *("-subj", f"/CN={name}", "-keyout", str(folder / f"{name}.key")),
            *("-out", str(folder / f"{name}.crt")),
        ],
        check=True,
        capture_output=True,
    )


class VerifyCase:
    @classmethod
    def setUpClass(cls) -> None:
        issued = tempfile.TemporaryDirectory()
        cls.addClassCleanup(issued.cleanup)
        cls.issued = Path(issued.name)
        _issue(cls.issued, "fresh", 90)
        _issue(cls.issued, "ending", 5)

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.instance = root / "mail stack"
        self.certs = self.instance / "volumes" / "certs"
        self.certs.mkdir(parents=True)
        self.probes = root / "probes"
        self.probes.mkdir()
        self.log = root / "s_client.log"
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (bin_dir / "openssl").symlink_to(OPENSSL_STUB)
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "STUB_OPENSSL": shutil.which("openssl"),
            "STUB_LOG": str(self.log),
            "STUB_PROBES": str(self.probes),
        }

    def deployed(self, cert: str, key: str) -> None:
        shutil.copy(self.issued / f"{cert}.crt", self.certs / "cert.pem")
        shutil.copy(self.issued / f"{key}.key", self.certs / "key.pem")

    def answers(self, endpoint: str, cert: str, verdict: str) -> None:
        """
        Args:
            endpoint: the ``host:port`` whose TLS handshake succeeds.
            cert: name of the issued certificate it presents.
            verdict: the verify result ``openssl s_client`` reports for it.
        """
        pem = (self.issued / f"{cert}.crt").read_text()  # nocheck: cache-read tempdir
        (self.probes / endpoint).write_text(
            f"CONNECTED(00000003)\n{pem}\n    Verify return code: {verdict}\n"
        )

    def verify(self, *args: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["sh", str(SCRIPT), *args],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def probed(self) -> list[dict[str, str]]:
        """Returns:
        The options of each s_client call mapped to their values, in call order.
        """
        text = self.log.read_text()  # nocheck: cache-read tempdir
        calls = [shlex.split(line)[1:] for line in text.splitlines()]
        return [dict(zip(call[::2], call[1::2], strict=True)) for call in calls]


class TestDeployedCertificate(VerifyCase, unittest.TestCase):
    def test_a_matching_pair_with_time_left_passes(self) -> None:
        self.deployed("fresh", "fresh")
        done = self.verify(str(self.instance))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_key_of_another_certificate_fails(self) -> None:
        self.deployed("fresh", "ending")
        done = self.verify(str(self.instance))
        self.assertNotEqual(
            done.returncode, 0, "a server cannot start TLS with this pair"
        )
        self.assertIn(str(self.certs), done.stderr)

    def test_a_certificate_that_ends_within_two_weeks_fails(self) -> None:
        self.deployed("ending", "ending")
        done = self.verify(str(self.instance))
        self.assertNotEqual(done.returncode, 0, "five days left passed the check")
        self.assertIn("14 days", done.stderr)

    def test_the_required_time_left_follows_the_environment(self) -> None:
        self.deployed("ending", "ending")
        lenient = self.verify(str(self.instance), CERT_TEST_MIN_DAYS="2")
        self.assertEqual(lenient.returncode, 0, lenient.stderr)
        self.deployed("fresh", "fresh")
        strict = self.verify(str(self.instance), CERT_TEST_MIN_DAYS="120")
        self.assertNotEqual(strict.returncode, 0, "90 days passed for 120")

    def test_a_stack_without_a_key_is_named(self) -> None:
        self.deployed("fresh", "fresh")
        (self.certs / "key.pem").unlink()
        done = self.verify(str(self.instance))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(str(self.certs), done.stderr)

    def test_a_file_that_is_no_certificate_is_named(self) -> None:
        self.deployed("fresh", "fresh")
        (self.certs / "cert.pem").write_text("<html>404</html>\n")
        done = self.verify(str(self.instance))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(str(self.certs / "cert.pem"), done.stderr)

    def test_having_nothing_to_check_is_no_success(self) -> None:
        done = self.verify(CERT_TEST_REMOTE_ENDPOINTS="")
        self.assertNotEqual(done.returncode, 0, "a check of nothing passed")


class TestLiveEndpoints(VerifyCase, unittest.TestCase):
    def test_an_endpoint_without_a_port_is_asked_for_its_own_name_on_443(
        self,
    ) -> None:
        self.answers("mail.example.test:443", "fresh", VERIFIED)
        done = self.verify(CERT_TEST_REMOTE_ENDPOINTS="mail.example.test")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.probed(),
            [
                {
                    "-connect": "mail.example.test:443",
                    "-servername": "mail.example.test",
                    "-verify_hostname": "mail.example.test",
                }
            ],
        )

    def test_a_dead_endpoint_fails_the_run_and_the_next_one_is_still_probed(
        self,
    ) -> None:
        self.answers("mail.example.test:993", "fresh", VERIFIED)
        done = self.verify(
            CERT_TEST_REMOTE_ENDPOINTS="mail.example.test:465 mail.example.test:993"
        )
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(
            [call["-connect"] for call in self.probed()],
            ["mail.example.test:465", "mail.example.test:993"],
        )
        self.assertIn("mail.example.test:465", done.stderr)
        self.assertNotIn("mail.example.test:993", done.stderr)

    def test_a_certificate_for_another_name_fails_with_the_reason(self) -> None:
        self.answers("mail.example.test:443", "fresh", "62 (hostname mismatch)")
        done = self.verify(CERT_TEST_REMOTE_ENDPOINTS="mail.example.test")
        self.assertNotEqual(done.returncode, 0, "a certificate for another host passed")
        self.assertIn("62 (hostname mismatch)", done.stderr)

    def test_a_trusted_certificate_about_to_end_fails(self) -> None:
        self.answers("mail.example.test:443", "ending", VERIFIED)
        done = self.verify(CERT_TEST_REMOTE_ENDPOINTS="mail.example.test")
        self.assertNotEqual(done.returncode, 0, "five days left passed the check")
        self.assertIn("14 days", done.stderr)

    def test_a_good_endpoint_does_not_hide_a_bad_local_key(self) -> None:
        self.deployed("fresh", "ending")
        self.answers("mail.example.test:443", "fresh", VERIFIED)
        done = self.verify(
            str(self.instance), CERT_TEST_REMOTE_ENDPOINTS="mail.example.test"
        )
        self.assertEqual(len(self.probed()), 1)
        self.assertNotEqual(done.returncode, 0, "the local mismatch got lost")


if __name__ == "__main__":
    unittest.main()
