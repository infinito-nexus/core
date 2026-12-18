from __future__ import annotations

import contextlib
import io
import json
import unittest
import unittest.mock as mock

from cli.administration.roles.manifest import read_manifest
from cli.contributing.role.submit import __main__ as cli
from tests.integration.cli.contributing.role.submit._fixtures import (
    AT,
    JOB_LIST,
    OWNER,
    TAG,
    TaggedCase,
)
from utils.roles.custom import MANIFEST_FILE

HEADER = (
    "# registry header\nweb-app-cst-cosmos:\n  url: https://github.com/a/cosmos.git\n"
    f"  version: v0.6.4\n  commit: {'c' * 40}\n  path: ansible/roles/web-app-cst-cosmos\n"
)


class TestSubmitCli(TaggedCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.core = self.tree.roles_dir.parent
        self.registry = self.core / MANIFEST_FILE
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text(HEADER, encoding="utf-8")
        self.job_list = self.root.parent / "job-list.json"
        self.job_list.write_bytes(JOB_LIST)

    def run_cli(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with (
            mock.patch.object(cli, "PROJECT_ROOT", self.core),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return cli.main(list(argv)), out.getvalue()

    def registry_text(self) -> str:
        return self.registry.read_text(  # nocheck: cache-read
            encoding="utf-8"
        )

    def submit(self, tag: str) -> int:
        options = {
            "--repository": str(self.root),
            "--url": self.url,
            "--tag": tag,
            "--maintainer": OWNER,
            "--bundled": "false",
            "--run": self.run_url,
            "--at": AT,
            "--job-list": str(self.job_list),
        }
        argv = [part for pair in options.items() for part in pair]
        code, _ = self.run_cli("entry", *argv)
        return code

    def test_entry_writes_a_valid_entry_and_keeps_the_rest(self):
        self.assertEqual(0, self.submit(TAG))
        self.assertTrue(self.registry_text().startswith(HEADER))
        registry, errors = read_manifest(self.registry, self.tree.roles_dir)
        self.assertEqual(([], {self.role}), (errors, set(registry.unbundled)))

    def test_a_second_submit_replaces_the_entry(self):
        self.submit(TAG)
        first = self.registry_text()
        self.submit(TAG)
        self.assertEqual(first, self.registry_text())

    def test_an_unknown_tag_writes_nothing(self):
        self.assertEqual(1, self.submit("v9.9.9"))
        self.assertEqual(HEADER, self.registry_text())

    def test_changed_prints_the_matrix_of_the_submitted_entry(self):
        self.submit(TAG)
        base = self.root.parent / "base.yml"
        base.write_text(HEADER, encoding="utf-8")
        code, out = self.run_cli("changed", "--base", str(base))
        self.assertEqual(
            (0, [self.role]), (code, [row["role"] for row in json.loads(out)])
        )

    def test_check_runs_the_submission_checks_of_the_listed_entry(self):
        self.submit(TAG)
        run_json = self.root.parent / "run.json"
        run_json.write_text(json.dumps(self.green()), encoding="utf-8")
        argv = ["check", "--role", self.role, "--repository", str(self.root)]
        argv += ["--run-json", str(run_json), "--job-list", str(self.job_list)]
        self.assertEqual(0, self.run_cli(*argv)[0])
        self.job_list.write_bytes(b"[]")
        self.assertEqual(1, self.run_cli(*argv)[0])


if __name__ == "__main__":
    unittest.main()
