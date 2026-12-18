import contextlib
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-peertube"
SCRIPT = ROLE / "files" / "python" / "rbac" / "sync.py"
SQL_DIR = ROLE / "files" / "sql" / "rbac"
SQL_FILES = ("link-preprovisioned-accounts.sql", "reconcile-roles.sql")
ROLE_IDS = {"administrator": 0, "moderator": 1, "user": 2}


def load_module():
    spec = importlib.util.spec_from_file_location("peertube_rbac_sync", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeDatabase:
    def __init__(self, linked, reconcile_output):
        self.linked = linked
        self.reconcile_output = reconcile_output
        self.runs = []

    def __call__(self, argv, **kwargs):
        script = kwargs["input"]
        forwarded = [argv[i + 1] for i, arg in enumerate(argv) if arg == "-e"]
        self.runs.append((script, forwarded, kwargs["env"]))
        if 'SET "pluginAuth"' in script:
            stdout = "".join(f"{username}\n" for username in self.linked)
        else:
            stdout = self.reconcile_output
        return subprocess.CompletedProcess(argv, 0, stdout=stdout, stderr="")


class PeertubeRbacSyncTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()
        self.workdir = tempfile.TemporaryDirectory()
        for name in SQL_FILES:
            (Path(self.workdir.name) / name).write_text(
                read_text(str(SQL_DIR / name)), encoding="utf-8"
            )
        self.previous = Path.cwd()
        os.chdir(self.workdir.name)

    def tearDown(self):
        os.chdir(self.previous)
        self.workdir.cleanup()

    def environ(self):
        return {
            "RBAC_SYNC_CONTAINER_BIN": "/usr/bin/container",
            "RBAC_SYNC_CID": "db1",
            "PGPASSWORD": "pg-secret",
            "PEERTUBE_DB_USER": "peertube",
            "PEERTUBE_DB_NAME": "peertube",
            "PEERTUBE_ROOT_USERNAME": "root",
            "PEERTUBE_RBAC_ROLE_IDS": json.dumps(ROLE_IDS),
            "PEERTUBE_OIDC_PLUGIN": "peertube-plugin-auth-openid-connect",
            "RBAC_MEMBERS": json.dumps({"administrator": [], "moderator": []}),
        }

    def run_main(self, database):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.mod.main(self.environ(), run=database)
        return stdout.getvalue().strip().splitlines()

    def test_linked_accounts_and_role_changes_are_reported(self):
        output = self.run_main(FakeDatabase(["bob"], "CHANGED bob role=1\n"))

        self.assertEqual(output, ["CHANGED bob linked", "CHANGED bob role=1"])

    def test_nothing_to_link_or_change_is_unchanged(self):
        output = self.run_main(FakeDatabase([], "UNCHANGED\n"))

        self.assertEqual(output, ["UNCHANGED"])

    def test_every_run_is_psql_in_the_database_container(self):
        database = FakeDatabase([], "UNCHANGED\n")
        self.run_main(database)

        self.assertEqual(2, len(database.runs))
        self.assertEqual(
            [forwarded for _, forwarded, _ in database.runs],
            [
                [
                    "PGPASSWORD",
                    "PEERTUBE_OIDC_PLUGIN",
                    "PEERTUBE_ROOT_USERNAME",
                    "RBAC_MEMBERS",
                ],
                [
                    "PGPASSWORD",
                    "RBAC_MEMBERS",
                    "PEERTUBE_RBAC_ROLE_IDS",
                    "PEERTUBE_OIDC_PLUGIN",
                ],
            ],
        )
        for script, forwarded, _ in database.runs:
            read = {
                line.split()[2]
                for line in script.splitlines()
                if line.startswith("\\getenv")
            }
            self.assertTrue(
                read <= set(forwarded), f"{read - set(forwarded)} not forwarded"
            )

    def test_the_ha_endpoint_is_forwarded_by_name_only_when_set(self):
        for host, port, expected in (
            ("", "", []),
            ("postgres", "5432", ["PGHOST", "PGPORT"]),
        ):
            with self.subTest(host=host):
                database = FakeDatabase([], "UNCHANGED\n")
                environ = {**self.environ(), "PGHOST": host, "PGPORT": port}
                with contextlib.redirect_stdout(io.StringIO()):
                    self.mod.main(environ, run=database)
                head = 1 + len(expected)
                for _, forwarded, _ in database.runs:
                    self.assertEqual(["PGPASSWORD", *expected], forwarded[:head])
                    self.assertNotIn("PGHOST", forwarded[head:])

    def test_a_dismissed_wizard_is_reported_beside_an_unchanged_role(self):
        output = self.run_main(
            FakeDatabase([], "UNCHANGED\nCHANGED alice setup wizard dismissed\n")
        )

        self.assertEqual(["CHANGED alice setup wizard dismissed"], output)

    def test_revoked_tokens_are_reported_as_changes(self):
        output = self.run_main(
            FakeDatabase([], "CHANGED mallory password tokens revoked\n")
        )

        self.assertEqual(["CHANGED mallory password tokens revoked"], output)


if __name__ == "__main__":
    unittest.main()
