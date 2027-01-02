# covers: roles/web-app-wazuh/files/shell/certs-entrypoint.sh roles/web-app-wazuh/tests/integration/python/fixtures/chown.sh
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-wazuh/files/shell/certs-entrypoint.sh"
CHOWN = PROJECT_ROOT / "roles/web-app-wazuh/tests/integration/python/fixtures/chown.sh"
LISTENER = "wazuh.manager-remoted|listener|wazuh.manager|DNS:wazuh.manager,DNS:node-1"
CERTIFICATES = (
    LISTENER,
    "wazuh.indexer|indexer|wazuh.indexer|DNS:wazuh.indexer",
    "wazuh.dashboard|dashboard|wazuh.dashboard|DNS:wazuh.dashboard",
    "admin|admin|admin|",
)
DAYS = {"valid": 825, "renewal": 60, "authority": 3650}
MISSING_IN_THE_IMAGE = "find"


class TestTheCertificatesFollowTheirList(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.certs = self.root / "certs"
        self.certs.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.bin / "chown").symlink_to(CHOWN)
        (self.bin / MISSING_IN_THE_IMAGE).write_text("#!/bin/sh\nexit 127\n")
        (self.bin / MISSING_IN_THE_IMAGE).chmod(0o755)

    def _run(
        self, lines: tuple[str, ...], breaks_at: str = "", **days: int
    ) -> subprocess.CompletedProcess[str]:
        """
        Args:
            lines: the lines of the list.
            breaks_at: ending of the file whose turn breaks the run off.
            days: what differs from :data:`DAYS`.
        """
        wanted = self.root / "certs.list"
        wanted.write_text("\n".join(lines) + "\n")
        return subprocess.run(
            [
                "bash",
                str(SCRIPT),
                str(wanted),
                str(self.certs),
                *map(str, (DAYS | days).values()),
            ],
            env={
                "PATH": f"{self.bin}:{os.environ['PATH']}",
                "WAZUH_SERVICE_GID": "1000",
                "FAKE_BREAKS_AT": breaks_at,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def _issue(
        self,
        *other: str,
        restarted: bool = True,
        **days: int,
    ) -> set[str]:
        """
        Args:
            other: the lines of the list, when they are not :data:`CERTIFICATES`.
            restarted: whether the restart that has to follow happened.
            days: what differs from :data:`DAYS`.

        Returns:
            The names the run replaced.
        """
        done = self._run(other or CERTIFICATES, **days)
        self.assertEqual(0, done.returncode, done.stderr)
        lines = done.stdout.splitlines()
        self.restart = "PENDING" in lines
        if restarted:
            (self.certs / "restart-pending").unlink(missing_ok=True)
        return {
            line.removeprefix("ISSUED ") for line in lines if line.startswith("ISSUED ")
        }

    def _openssl(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["openssl", *args], capture_output=True, text=True, check=False
        )

    def _accepts(self, authority: Path, name: str, *check: str) -> bool:
        return (
            self._openssl(
                "verify",
                "-CAfile",
                str(authority),
                *check,
                str(self.certs / f"{name}.pem"),
            ).returncode
            == 0
        )

    def test_the_first_run_issues_everything_and_the_second_nothing(self) -> None:
        self.assertEqual(
            {
                "root-ca",
                "wazuh.manager-remoted",
                "wazuh.indexer",
                "wazuh.dashboard",
                "admin",
            },
            self._issue(),
        )
        self.assertEqual(set(), self._issue())

    def test_a_listener_answers_only_under_the_names_of_the_list(self) -> None:
        self._issue()
        authority = self.certs / "root-ca.pem"
        name = "wazuh.manager-remoted"
        self.assertTrue(self._accepts(authority, name, "-verify_hostname", "node-1"))
        self.assertFalse(self._accepts(authority, name, "-verify_hostname", "node-2"))

    def test_a_certificate_near_its_end_is_replaced_under_the_same_authority(
        self,
    ) -> None:
        self._issue(valid=20)
        trusted = self.root / "trusted-by-an-agent.pem"
        shutil.copy(self.certs / "root-ca.pem", trusted)
        renewed = self._issue()
        self.assertNotIn("root-ca", renewed)
        self.assertIn("wazuh.manager-remoted", renewed)
        self.assertTrue(self._accepts(trusted, "wazuh.manager-remoted"))
        self.assertEqual(set(), self._issue())

    def test_an_authority_near_its_end_keeps_its_key(self) -> None:
        self._issue(authority=DAYS["valid"] + 1)
        trusted = self.root / "trusted-by-an-agent.pem"
        shutil.copy(self.certs / "root-ca.pem", trusted)
        self.assertEqual({"root-ca"}, self._issue(valid=DAYS["valid"] + 2))
        for authority in (trusted, self.certs / "root-ca.pem"):
            with self.subTest(authority=authority.name):
                self.assertTrue(self._accepts(authority, "wazuh.manager-remoted"))

    def test_a_new_address_replaces_only_its_certificate(self) -> None:
        self._issue()
        moved = LISTENER.replace("node-1", "node-2")
        self.assertEqual(
            {"wazuh.manager-remoted"}, self._issue(moved, *CERTIFICATES[1:])
        )

    def test_a_run_that_broke_off_leaves_no_certificate_of_another_line(self) -> None:
        self._issue()
        moved = LISTENER.replace("node-1", "node-2")
        broken = self._run((moved, *CERTIFICATES[1:]), breaks_at=".spec")
        self.assertNotEqual(0, broken.returncode)
        self._issue()
        authority, name = self.certs / "root-ca.pem", "wazuh.manager-remoted"
        self.assertTrue(self._accepts(authority, name, "-verify_hostname", "node-1"))
        self.assertFalse(self._accepts(authority, name, "-verify_hostname", "node-2"))

    def test_a_lost_authority_key_replaces_every_certificate(self) -> None:
        issued = self._issue()
        (self.certs / "root-ca-key.pem").unlink()
        self.assertEqual(issued, self._issue())

    def test_a_key_of_another_certificate_is_not_kept(self) -> None:
        self._issue()
        shutil.copy(
            self.certs / "wazuh.indexer-key.pem",
            self.certs / "wazuh.dashboard-key.pem",
        )
        self.assertEqual({"wazuh.dashboard"}, self._issue())

    def test_a_file_outside_the_list_is_removed(self) -> None:
        self._issue()
        self._issue(*CERTIFICATES[:-1])
        self.assertFalse((self.certs / "admin.pem").exists())
        self.assertFalse((self.certs / "admin-key.pem").exists())

    def test_an_issued_certificate_asks_for_a_restart_until_it_happened(
        self,
    ) -> None:
        self._issue(restarted=False)
        self.assertTrue(self.restart)
        self.assertEqual(set(), self._issue())
        self.assertTrue(self.restart)
        self._issue()
        self.assertFalse(self.restart)

    def test_only_the_owner_reads_the_keys_of_the_authority_and_the_admin(
        self,
    ) -> None:
        self._issue()
        for name in ("root-ca-key.pem", "admin-key.pem"):
            with self.subTest(name=name):
                self.assertEqual(0o600, (self.certs / name).stat().st_mode & 0o777)


if __name__ == "__main__":
    unittest.main()
