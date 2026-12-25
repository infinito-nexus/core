# covers: group_vars/all/08_networks.yml roles/** templates/roles/licenses/** templates/roles/repository/** templates/roles/skeleton/**
from __future__ import annotations

import contextlib
import io
import unittest
import unittest.mock as mock
from pathlib import Path

from cli.contributing.role.repository.pin import PIN_FILE
from cli.contributing.role.repository.render import CALLER, ROLES_DIR
from cli.contributing.role.verify import __main__ as cli
from cli.contributing.role.verify import jobs
from cli.contributing.role.verify.hashes import sha256
from tests.unit.python.cli.contributing.role.repository._fixtures import (
    APPLICATION,
    RepositoryCase,
    manifest,
)

LISTED = [{"apps": APPLICATION["role"], "mode": "compose", "variant": ""}]


class TestVerify(RepositoryCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.parsed = manifest(APPLICATION)
        self.root = self.render(self.parsed)
        self.job_list = self.root.parent / "job-list.json"
        self.roles = self.root.parent / "core"
        (self.roles / ROLES_DIR / self.parsed.role).mkdir(parents=True)

    def run_cli(self, listed: list[dict], *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with (
            mock.patch.object(jobs, "job_list", return_value=listed),
            mock.patch.object(cli, "job_list", return_value=listed),
            mock.patch.object(cli, "PROJECT_ROOT", self.roles),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return cli.main(list(argv)), out.getvalue()

    def jobs(self, listed: list[dict]) -> int:
        code, _ = self.run_cli(
            listed,
            "jobs",
            "--role",
            self.parsed.role,
            "--output",
            str(self.job_list),
        )
        return code

    def check(self) -> tuple[int, str]:
        return self.run_cli(
            LISTED,
            "check",
            "--repository",
            str(self.root),
            "--role",
            self.parsed.role,
            "--job-list",
            str(self.job_list),
        )

    def test_the_list_jobs_writes_passes_check_with_its_three_hashes(self):
        self.assertEqual(0, self.jobs(LISTED))
        code, out = self.check()
        caller = (self.root / CALLER).read_bytes()  # nocheck: cache-read
        listed = self.job_list.read_bytes()  # nocheck: cache-read
        self.assertEqual(
            (
                0,
                [
                    f"caller_sha256 {sha256(caller)}",
                    f"commit {self.parsed.core.commit}",
                    f"jobs_sha256 {sha256(listed)}",
                ],
            ),
            (code, out.splitlines()),
        )

    def test_every_drift_fails_check(self):
        drifts = {
            "caller": lambda: (self.root / CALLER).write_text("x", encoding="utf-8"),
            "pin": lambda: Path.unlink(self.root / PIN_FILE),
            "jobs": lambda: self.job_list.write_text("[]", encoding="utf-8"),
            "role": lambda: (self.root / ROLES_DIR / self.parsed.role).rename(
                self.root / ROLES_DIR / "elsewhere"
            ),
        }
        for name, drift in drifts.items():
            with self.subTest(drift=name):
                self.setUp()
                self.assertEqual(0, self.jobs(LISTED))
                drift()
                self.assertEqual(1, self.check()[0])

    def test_a_role_without_jobs_writes_no_list(self):
        self.assertEqual(1, self.jobs([]))
        self.assertFalse(self.job_list.exists())

    def test_a_role_not_placed_in_core_writes_no_list(self):
        (self.roles / ROLES_DIR / self.parsed.role).rmdir()
        self.assertEqual(1, self.jobs(LISTED))
        self.assertFalse(self.job_list.exists())


if __name__ == "__main__":
    unittest.main()
