from __future__ import annotations

import json
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-odoo/files/shell/docker-entrypoint-odoo.sh"
FIXTURES = Path(__file__).parent / "fixtures"
UPSTREAM = "exec /entrypoint.sh"
PASSWORD = "$2b$12$a 'b\" c"
CONFIGURATION = f"""\
[options]
; Database settings
db_host = postgres
db_port = 5433
db_user = odoo
db_password = {PASSWORD}
db_name = odoo_prod
"""
WITH_MODULES = {"ODOO_INIT_MODULES": "base,web"}


class TestDockerEntrypointOdoo(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.mark = self.scratch / "data" / "update-pending"
        for folder in ("bin", "data", "lib"):
            (self.scratch / folder).mkdir()
        for name in ("odoo", "wait-for-psql.py", "entrypoint.sh"):
            (self.scratch / "bin" / name).symlink_to(FIXTURES / "record.sh")
        (self.scratch / "lib/psycopg2.py").symlink_to(FIXTURES / "_database.py")
        (self.scratch / "odoo.conf").write_text(CONFIGURATION, encoding="utf-8")
        source = read_text(str(SCRIPT))
        self.assertIn(UPSTREAM, source)
        self.script = self.scratch / SCRIPT.name
        self.script.write_text(
            source.replace(UPSTREAM, f"exec {self.scratch / 'bin/entrypoint.sh'}"),
            encoding="utf-8",
        )
        self.paths = {
            "ODOO_RC": str(self.scratch / "odoo.conf"),
            "ODOO_UPDATE_MARKER": str(self.mark),
        }

    def start(self, variables: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.script), "odoo", "--db-filter=^my db$"],
            capture_output=True,
            check=False,
            env={
                "PATH": f"{self.scratch / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "PYTHONPATH": str(self.scratch / "lib"),
                "PYTHONDONTWRITEBYTECODE": "1",
                "STUB_DIR": str(self.scratch),
                **variables,
            },
            text=True,
        )

    def calls(self) -> list[list[str]]:
        log = self.scratch / "calls"
        if not log.exists():
            return []
        text = log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        return [shlex.split(line) for line in text.splitlines()]

    def names(self) -> list[str]:
        return [call[0] for call in self.calls()]

    def runs(self) -> list[list[str]]:
        return [call[1:] for call in self.calls() if call[0] == "odoo"]

    def test_without_modules_it_serves_and_asks_no_database(self) -> None:
        done = self.start(self.paths)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.calls(), [["entrypoint.sh", "odoo", "--db-filter=^my db$"]]
        )

    def test_a_start_without_the_path_of_the_update_mark_is_refused(self) -> None:
        del self.paths["ODOO_UPDATE_MARKER"]
        done = self.start(self.paths | WITH_MODULES)
        self.assertEqual(self.calls(), [])
        self.assertNotEqual(done.returncode, 0, done.stdout)

    def test_every_connection_value_comes_whole_from_the_configuration(self) -> None:
        done = self.start(self.paths | WITH_MODULES)
        self.assertEqual(done.returncode, 0, done.stderr)
        waited = self.calls()[0]
        given = dict(zip(waited[1::2], waited[2::2], strict=True))
        self.assertEqual(
            [given[f"--db_{name}"] for name in ("host", "port", "user", "password")],
            ["postgres", "5433", "odoo", PASSWORD],
        )
        connection = json.loads(
            (self.scratch / "connection").read_text()  # nocheck: cache-read tempdir
        )
        self.assertEqual(
            connection,
            {
                "host": "postgres",
                "port": "5433",
                "user": "odoo",
                "password": PASSWORD,
                "dbname": "odoo_prod",
            },
        )

    def test_a_database_that_never_answers_keeps_odoo_from_starting(self) -> None:
        (self.scratch / "fail.wait-for-psql.py").touch()
        done = self.start(self.paths | WITH_MODULES)
        self.assertEqual(self.names(), ["wait-for-psql.py"])
        self.assertNotEqual(done.returncode, 0, done.stdout)

    def test_an_empty_database_gets_its_modules_before_odoo_serves(self) -> None:
        done = self.start(self.paths | WITH_MODULES)
        self.assertEqual(done.returncode, 0, done.stderr)
        (run,) = self.runs()
        for argument in ("--database=odoo_prod", "--init=base,web"):
            self.assertIn(argument, run)
        self.assertIn("--stop-after-init", run, "the installation would never return")
        self.assertEqual(self.names()[-1], "entrypoint.sh")

    def test_a_second_replica_waits_before_it_looks_for_the_installation(self) -> None:
        self.start(self.paths | WITH_MODULES)
        self.assertEqual(
            self.names(),
            ["wait-for-psql.py", "lock", "look", "odoo", "unlock", "entrypoint.sh"],
            "two replicas would install the same database",
        )

    def test_a_failed_installation_is_not_served(self) -> None:
        (self.scratch / "fail.odoo").touch()
        done = self.start(self.paths | WITH_MODULES)
        self.assertNotIn("entrypoint.sh", self.names())
        self.assertNotEqual(done.returncode, 0, done.stdout)

    def test_an_installed_database_without_a_mark_is_served_as_it_is(self) -> None:
        (self.scratch / "installed").touch()
        done = self.start(self.paths | WITH_MODULES)
        self.assertEqual(self.runs(), [], "the start changes an installed database")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.names()[-1], "entrypoint.sh")

    def test_every_module_of_a_marked_database_is_updated_by_one_start_only(
        self,
    ) -> None:
        (self.scratch / "installed").touch()
        self.mark.touch()
        for _ in range(2):
            done = self.start(self.paths | WITH_MODULES)
            self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.runs()), 1, self.runs())
        (run,) = self.runs()
        self.assertIn("--database=odoo_prod", run)
        self.assertIn("-u all", " ".join(run), "the mark is gone and nothing updated")
        self.assertIn("--stop-after-init", run, "the update would never return")

    def test_a_failed_update_is_not_served_and_stays_due(self) -> None:
        (self.scratch / "installed").touch()
        (self.scratch / "fail.odoo").touch()
        self.mark.touch()
        done = self.start(self.paths | WITH_MODULES)
        self.assertNotIn("entrypoint.sh", self.names())
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertTrue(self.mark.exists(), "the next start would skip the update")


if __name__ == "__main__":
    unittest.main()
