from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

from ._fake_engine import CONTAINER, STOCK, FakeEngine

SCRIPT = (
    PROJECT_ROOT
    / "roles/svc-db-postgres/files/shell/set_postgres_superuser_password.sh"
)
AWKWARD = 'it\'s "$HOME" `id` \\n 100%'


class TestSetPostgresSuperuserPassword(unittest.TestCase):
    def engine(self, **state: str) -> FakeEngine:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        engine = FakeEngine(Path(tmp.name), **STOCK | state)
        engine.install("container", "container")
        return engine

    def realign(
        self, engine: FakeEngine, password: str, lookup: str
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(SCRIPT), lookup, engine.read("role")],
            env=engine.env(),
            input=password,
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_rules_are_back(self, engine: FakeEngine) -> None:
        self.assertEqual(
            engine.hba.read_text(),  # nocheck: cache-read tempdir
            engine.rules,
            "pg_hba.conf keeps the rule of the password check",
        )
        self.assertEqual(engine.read("loaded_hba"), engine.rules)
        self.assertEqual(
            [path.name for path in engine.hba.parent.iterdir()], ["pg_hba.conf"]
        )

    def test_a_rotated_password_is_written_character_by_character(self) -> None:
        engine = self.engine()
        done = self.realign(engine, AWKWARD, lookup=CONTAINER)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(engine.read("password"), AWKWARD)

    def test_a_rotated_password_is_reported_although_the_image_trusts_loopback(
        self,
    ) -> None:
        done = self.realign(self.engine(), "new", lookup=CONTAINER)
        self.assertIn("[CHANGED]", done.stdout)

    def test_the_rules_of_the_engine_are_restored_after_a_change(self) -> None:
        engine = self.engine()
        self.realign(engine, "new", lookup=CONTAINER)
        self.assert_rules_are_back(engine)

    def test_a_password_that_works_already_leaves_the_engine_alone(self) -> None:
        engine = self.engine(before=AWKWARD)
        done = self.realign(engine, AWKWARD, lookup=CONTAINER)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("[UNCHANGED]", done.stdout)
        self.assertNotIn(
            "pg_reload_conf",
            engine.read("container.log"),
            "a second run rewrites pg_hba.conf of a running engine",
        )

    def test_an_engine_that_trusts_everybody_still_gets_the_password(self) -> None:
        engine = self.engine(method="trust")
        self.realign(engine, "new", lookup=CONTAINER)
        self.assertEqual(
            engine.read("password"),
            "new",
            "a login that accepts any password was taken as proof of this one",
        )

    def test_a_dedicated_engine_changes_the_role_it_was_initialised_with(self) -> None:
        engine = self.engine(role="matrix_user")
        done = self.realign(engine, "new", lookup=CONTAINER)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(engine.read("password"), "new")

    def test_a_container_given_as_a_lookup_command_is_resolved(self) -> None:
        engine = self.engine()
        done = self.realign(engine, "new", lookup=f'"$(printf {CONTAINER})"')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(engine.read("password"), "new")

    def test_a_refused_change_is_tried_again(self) -> None:
        engine = self.engine()
        (engine.state / "alter_failures").write_text("2")
        done = self.realign(engine, "new", lookup=CONTAINER)
        self.assertIn("[CHANGED]", done.stdout, done.stderr)
        self.assert_rules_are_back(engine)

    def test_a_password_that_does_not_work_afterwards_fails_the_run(self) -> None:
        engine = self.engine()
        (engine.state / "alter_is_lost").touch()
        done = self.realign(engine, "new", lookup=CONTAINER)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("[FAIL]", done.stderr)
        self.assert_rules_are_back(engine)

    def test_an_empty_password_is_refused(self) -> None:
        engine = self.engine()
        done = self.realign(engine, "", lookup=CONTAINER)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(engine.read("password"), "old")

    def test_the_password_is_no_argument_of_any_call(self) -> None:
        engine = self.engine()
        self.realign(engine, "visible-in-ps", lookup=CONTAINER)
        self.assertNotIn(
            "visible-in-ps",
            engine.read("container.log"),
            "every user of the host can read the arguments of a process",
        )


if __name__ == "__main__":
    unittest.main()
