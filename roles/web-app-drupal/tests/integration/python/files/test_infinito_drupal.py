import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-drupal/files/shell/infinito-drupal.sh"
DUMP = "before-update.sql"
OPEN = '{"node_update_11501": {}}'
HEALTHY = {
    "blockers": "",
    "bootstrap": "Successful",
    "install_task": "done",
    "pending": OPEN,
}

DRUSH_STUB = """#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "$1" >>calls
for argument in "$@"; do
  case "${argument}" in
    --file=*) cp "${argument#*=}" database; exit 0 ;;
    --result-file=*) cp database "${argument#*=}"; exit 0 ;;
  esac
done
case "$1" in
  sql:query) [ ! -e unreachable ] || exit 1; wc --lines <database ;;
  core:status) cat bootstrap ;;
  state:get) cat install_task ;;
  site:install) echo installed >database ;;
  updatedb:status) cat pending ;;
  php:script) cat blockers ;;
  sql:drop) : >database ;;
  updatedb) echo changed >>database; exec bash updatedb ;;
esac
"""


class TestInfinitoDrupal(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.site = Path(temporary.name, "site")
        self.dumps = Path(temporary.name, "dumps")
        programs = Path(temporary.name, "bin")
        for directory in (self.site, self.dumps, programs):
            directory.mkdir()
        stub = programs / "drush"
        stub.write_text(DRUSH_STUB)
        stub.chmod(0o755)
        self.environment = {
            **os.environ,
            "PATH": f"{programs}{os.pathsep}{os.environ['PATH']}",
        }
        self.dump = self.dumps / DUMP
        self.database = self.site / "database"
        self.database.write_text("old\n")
        self.given(**HEALTHY, updatedb=": >pending")

    def given(self, **state: str) -> None:
        for name, content in state.items():
            (self.site / name).write_text(content)

    def run_script(self, *arguments: str) -> tuple[int, str]:
        done = subprocess.run(
            ["bash", str(SCRIPT), *arguments],
            cwd=self.site,
            env=self.environment,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        return done.returncode, done.stdout.strip().rpartition("\n")[2]

    def install(self) -> tuple[int, str]:
        return self.run_script("install", "Site", "site@example.invalid")

    def pending(self) -> tuple[int, str]:
        return self.run_script("pending", str(self.dumps))

    def update(self, seconds: str) -> tuple[int, str]:
        return self.run_script("update", str(self.dumps), seconds)

    def content(self, path: Path) -> str:
        return path.read_text()  # nocheck: cache-read - state of the stand-in site, rewritten by the script under test

    def calls(self) -> list[str]:
        return self.content(self.site / "calls").split()

    def test_install_fills_an_empty_database_once(self):
        self.database.write_text("")
        self.given(pending="")
        self.assertEqual((0, "installed"), self.install())
        self.assertEqual((0, "current"), self.install())
        self.assertEqual(1, self.calls().count("site:install"))

    def test_install_drops_what_the_cache_holds_of_a_site_that_exists(self):
        self.given(pending="")
        self.assertEqual((0, "current"), self.install())
        self.assertIn("cache:rebuild", self.calls())

    def test_install_accepts_no_database_that_still_needs_updates(self):
        code, _ = self.install()
        self.assertNotEqual(0, code)
        self.assertNotIn("cache:rebuild", self.calls())
        self.assertNotIn("pm:install", self.calls())

    def test_a_site_that_cannot_be_judged_is_neither_wiped_nor_accepted(self):
        for state in (
            {"unreachable": ""},
            {"bootstrap": ""},
            {"install_task": "install_profile_modules"},
        ):
            for command in (self.install, self.pending):
                with self.subTest(state, command=command.__name__):
                    self.given(**state)
                    code, _ = command()
                    self.assertNotEqual(0, code)
                    self.assertNotIn("site:install", self.calls())
                    self.assertEqual("old\n", self.content(self.database))
                    self.given(**HEALTHY)
                    (self.site / "unreachable").unlink(missing_ok=True)

    def test_pending_tells_whether_an_update_is_needed_and_changes_nothing(self):
        for updates, expected in {
            OPEN: "pending",
            "": "current",
            "[]": "current",
        }.items():
            with self.subTest(updates):
                self.given(pending=updates)
                self.assertEqual((0, expected), self.pending())
                self.assertEqual("old\n", self.content(self.database))
                self.assertEqual([], list(self.dumps.iterdir()))

    def test_updates_that_drupal_refuses_never_start(self):
        self.given(blockers="Node: the installed version is too old")
        for command in (self.pending, lambda: self.update("30")):
            code, answer = command()
            self.assertNotEqual(0, code)
            self.assertEqual("", answer)
            self.assertNotIn("updatedb", self.calls())

    def test_a_database_without_updates_is_not_held_up_by_a_requirement(self):
        self.given(pending="", blockers="Node: the installed version is too old")
        self.assertEqual((0, "current"), self.pending())

    def test_an_unknown_state_of_the_updates_is_an_error(self):
        for unknown in ("pending", "blockers"):
            (self.site / unknown).unlink()
            for command in (self.pending, lambda: self.update("30")):
                with self.subTest(unknown):
                    code, answer = command()
                    self.assertNotEqual(0, code)
                    self.assertEqual("", answer)
                    self.assertNotIn("updatedb", self.calls())
            self.given(**HEALTHY)

    def test_update_leaves_a_current_site_alone(self):
        self.given(pending="[]")
        self.assertEqual((0, "current"), self.update("30"))
        self.assertEqual("old\n", self.content(self.database))
        self.assertEqual([], list(self.dumps.iterdir()))

    def test_update_keeps_no_dump_after_it_succeeded(self):
        self.assertEqual((0, "updated"), self.update("30"))
        self.assertEqual("old\nchanged\n", self.content(self.database))
        self.assertEqual([], list(self.dumps.iterdir()))

    def test_update_brings_the_old_database_back_unless_every_update_ran(self):
        for behaviour in ("exit 1", "exec sleep 30", "exit 0", "rm pending"):
            with self.subTest(behaviour):
                self.given(**HEALTHY, updatedb=behaviour)
                code, _ = self.update("1")
                self.assertNotEqual(0, code)
                self.assertIn("updatedb", self.calls())
                self.assertEqual("old\n", self.content(self.database))
                self.assertEqual([], list(self.dumps.iterdir()))

    def test_a_dump_that_is_left_stops_every_step(self):
        self.dump.write_text("older\n")
        for command in (self.pending, lambda: self.update("30")):
            code, _ = command()
            self.assertNotEqual(0, code)
            self.assertEqual("older\n", self.content(self.dump))
            self.assertEqual("old\n", self.content(self.database))

    def test_the_dump_is_closed_to_other_users(self):
        self.given(updatedb=f"stat --format=%a '{self.dump}' >mode; : >pending")
        self.update("30")
        self.assertEqual("600", self.content(self.site / "mode").strip())

    def test_restore_brings_a_left_dump_back(self):
        self.dump.write_text("older\n")
        self.assertEqual((0, "restored"), self.run_script("restore", str(self.dumps)))
        self.assertEqual("older\n", self.content(self.database))
        self.assertFalse(self.dump.exists())

    def test_restore_drops_nothing_without_a_dump(self):
        code, _ = self.run_script("restore", str(self.dumps))
        self.assertNotEqual(0, code)
        self.assertEqual("old\n", self.content(self.database))


if __name__ == "__main__":
    unittest.main()
