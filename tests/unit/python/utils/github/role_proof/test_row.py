# covers: utils/github/role_proof/row.py cli/meta/ci/roles/runtime/csvio.py roles/test-e2e-cli/tasks/run_one.yml tests/unit/python/utils/github/role_proof/fixtures/**
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.meta.ci.roles.runtime.csvio import write_csv
from cli.meta.ci.roles.runtime.model import RoleRuntime
from utils.github.role_proof.row import role_proofs

from ._samples import cli_log, put_report


class TestRoleProofs(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name in ("svc-db-mariadb", "sys-ctl-alm", "web-app-taiga", "web-app-gitea"):
            (self.root / "roles" / name).mkdir(parents=True)

    def found(self):
        proofs = role_proofs(
            runtimes=self.root / "runtimes.csv",
            log=self.root / "ansible.log",
            reports=self.root / "reports",
            roles_dir=self.root / "roles",
        )
        return {entry.role: entry for entry in proofs}

    def test_the_three_sources_of_a_row_are_joined_per_role(self):
        write_csv(
            self.root / "runtimes.csv",
            [
                RoleRuntime(role=name, seconds=1.0, hosts=hosts)
                for name, hosts in {
                    "total": "",
                    "ansible.builtin.include_role": "n1=executed",
                    "sys-ctl-alm": "n1=skipped n2=executed",
                    "web-app-gitea": "n1=skipped",
                }.items()
            ],
        )
        log = cli_log("svc-db-mariadb", 0, "good")
        (self.root / "ansible.log").write_text(log, encoding="utf-8")
        put_report("passed", self.root / "reports/web-app-taiga/variant-0/initial")
        found = self.found()
        self.assertEqual(
            {name: (len(e.browser), len(e.cli)) for name, e in found.items()},
            {"svc-db-mariadb": (0, 1), "sys-ctl-alm": (0, 0), "web-app-taiga": (1, 0)},
        )

    def test_a_skip_line_keeps_only_words_the_files_of_the_test_hold(self):
        shared = self.root / "roles/test-e2e-cli/files/run.sh"
        shared.parent.mkdir(parents=True)
        shared.write_text('echo "SKIPPED: no login for ${user}"\n', encoding="utf-8")
        own = self.root / "roles/svc-db-mariadb/tests"
        own.mkdir()
        (own / "logo.png").write_bytes(b"\x89PNG\xff")
        (own / "test.sh").write_text('fail "password refused"\n', encoding="utf-8")
        other = self.root / "roles/web-app-gitea/README.md"
        other.write_text("Sunshine\n", encoding="utf-8")
        printed = "SKIPPED: no login for anna, password Sunshine/refused refused."
        log = cli_log("svc-db-mariadb", 0, printed)
        (self.root / "ansible.log").write_text(log, encoding="utf-8")
        (run,) = self.found()["svc-db-mariadb"].cli
        self.assertEqual(run.skips, ("SKIP no login for ... password ... refused.",))

    def test_a_deploy_that_never_started_ran_no_role(self):
        self.assertEqual(self.found(), {})


if __name__ == "__main__":
    unittest.main()
