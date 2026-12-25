from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from . import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-stalwart/files/shell/carry_over_webmail_db.sh"
FIXTURES = Path(__file__).parent / "fixtures"
CONTAINER = "mail_webmail"
VOLUME = "mail_webmail_db"
DATABASE = Path("/data/db/store.db")
OTHER_MOUNT = "/srv/app\n"


def _write_contact(database: Path, name: str) -> None:
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("CREATE TABLE IF NOT EXISTS contacts (name TEXT)")
        connection.execute("INSERT INTO contacts VALUES (?)", (name,))


def _contacts(database: Path) -> list[str]:
    with closing(sqlite3.connect(database)) as connection:
        return [name for (name,) in connection.execute("SELECT name FROM contacts")]


class _CarryOverCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        for name in ("bin", "containers", "volumes"):
            (self.root / name).mkdir()
        (self.root / "bin" / "container").symlink_to(FIXTURES / "container.sh")
        self.layer = self.root / "containers" / CONTAINER / "layer"
        self.in_layer = self.layer / DATABASE.relative_to("/")
        self.volume = self.root / "volumes" / VOLUME
        self.on_volume = self.volume / DATABASE.name

    def old_container(self, *, contact: str | None, mounts: str) -> None:
        self.layer.mkdir(parents=True)
        (self.layer.parent / "mounts").write_text(mounts)
        self.set_running(True)
        if contact is not None:
            _write_contact(self.in_layer, contact)

    def set_running(self, running: bool) -> None:
        (self.layer.parent / "running").write_text(f"{str(running).lower()}\n")

    def set_aside(self) -> list[list[str]]:
        return [
            _contacts(folder / DATABASE.name)
            for folder in self.volume.glob("replaced.*")
        ]

    def run_script(self) -> subprocess.CompletedProcess:
        (self.root / "calls").write_text("")
        return subprocess.run(
            ["/bin/bash", str(SCRIPT)],
            env={
                **os.environ,
                "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
                "STUB_ROOT": str(self.root),
                "WEBMAIL_CONTAINER": CONTAINER,
                "WEBMAIL_DB_FILE": str(DATABASE),
                "WEBMAIL_DB_VOLUME": VOLUME,
                "WEBMAIL_PROJECT": "mail",
                "WEBMAIL_VOLUME_KEY": "webmail_db",
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def calls(self) -> list[str]:
        log = self.root / "calls"
        return log.read_text().splitlines()  # nocheck: cache-read stand-in log


class TestAnOldContainerHandsItsDatabaseOver(_CarryOverCase):
    def setUp(self) -> None:
        super().setUp()
        self.old_container(contact="Ada", mounts=OTHER_MOUNT)

    def test_the_address_book_is_on_the_volume(self) -> None:
        result = self.run_script()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("COPIED", result.stdout)
        self.assertEqual(_contacts(self.on_volume), ["Ada"])

    def test_the_container_stops_before_the_copy(self) -> None:
        self.run_script()

        calls = self.calls()
        self.assertLess(calls.index("container stop"), calls.index("container cp"))

    def test_an_unfinished_transaction_travels_with_the_database(self) -> None:
        journal = f"{DATABASE.name}-journal"
        self.in_layer.with_name(journal).write_text("unfinished")

        self.run_script()

        self.assertTrue((self.volume / journal).is_file())

    def test_only_the_database_directory_is_left_on_the_volume(self) -> None:
        self.run_script()

        self.assertEqual([path.name for path in self.volume.iterdir()], [DATABASE.name])

    def test_the_copy_of_a_killed_run_is_set_aside_and_not_deleted(self) -> None:
        _write_contact(self.volume / "incoming.killed" / DATABASE.name, "Grace")

        self.run_script()

        self.assertEqual(_contacts(self.on_volume), ["Ada"])
        [kept] = self.volume.glob(f"replaced.*/incoming.killed/{DATABASE.name}")
        self.assertEqual(_contacts(kept), ["Grace"])

    def test_a_failed_copy_brings_the_old_webmail_back(self) -> None:
        (self.root / "copy-fails").touch()

        result = self.run_script()

        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.calls()[-1], "container start")
        self.assertFalse(self.on_volume.exists())

    def test_the_run_after_a_failed_copy_succeeds(self) -> None:
        (self.root / "copy-fails").touch()
        self.run_script()
        (self.root / "copy-fails").unlink()

        self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual(_contacts(self.on_volume), ["Ada"])

    def test_a_copy_without_the_database_brings_the_old_webmail_back(self) -> None:
        (self.root / "copy-is-empty").touch()

        result = self.run_script()

        self.assertEqual(result.returncode, 1)
        self.assertIn("FAILED", result.stderr)
        self.assertEqual(self.calls()[-1], "container start")
        self.assertFalse(self.on_volume.exists())

    def test_a_webmail_that_was_stopped_before_stays_stopped(self) -> None:
        self.set_running(False)
        (self.root / "copy-fails").touch()

        self.assertEqual(self.run_script().returncode, 1)
        self.assertNotIn("container start", self.calls())


class TestAnotherAttemptAfterAnAbortedDeploy(_CarryOverCase):
    def setUp(self) -> None:
        super().setUp()
        self.old_container(contact="Ada", mounts=OTHER_MOUNT)
        self.run_script()

    def test_a_contact_written_since_then_arrives_too(self) -> None:
        _write_contact(self.in_layer, "Bob")

        self.assertIn("COPIED", self.run_script().stdout)
        self.assertEqual(_contacts(self.on_volume), ["Ada", "Bob"])

    def test_the_earlier_database_is_set_aside_and_named(self) -> None:
        _write_contact(self.in_layer, "Bob")

        self.assertIn(f"{self.volume}/replaced.", self.run_script().stdout)
        self.assertEqual(self.set_aside(), [["Ada"]])

    def test_a_journal_of_the_earlier_database_does_not_reach_the_new_one(self) -> None:
        journal = self.volume / f"{DATABASE.name}-journal"
        journal.write_text("belongs to the earlier database")
        _write_contact(self.in_layer, "Bob")

        self.run_script()

        self.assertFalse(journal.exists())

    def test_a_journal_left_without_its_database_does_not_reach_the_new_one(
        self,
    ) -> None:
        journal = self.volume / f"{DATABASE.name}-journal"
        self.on_volume.rename(journal)

        self.run_script()

        self.assertFalse(journal.exists())
        self.assertEqual(_contacts(self.on_volume), ["Ada"])

    def test_an_address_book_an_empty_one_replaces_is_kept(self) -> None:
        self.in_layer.unlink()
        with closing(sqlite3.connect(self.in_layer)) as connection:
            connection.execute("CREATE TABLE contacts (name TEXT)")

        self.run_script()

        self.assertEqual(_contacts(self.on_volume), [])
        self.assertEqual(self.set_aside(), [["Ada"]])


class TestNothingElseIsTouched(_CarryOverCase):
    def assert_untouched(self, result: subprocess.CompletedProcess) -> None:
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("COPIED", result.stdout)
        self.assertNotIn("container stop", self.calls())

    def test_a_first_installation_gets_no_volume_from_here(self) -> None:
        self.assert_untouched(self.run_script())
        self.assertFalse(self.volume.exists())

    def test_a_container_without_a_database_keeps_running(self) -> None:
        self.old_container(contact=None, mounts=OTHER_MOUNT)

        self.assert_untouched(self.run_script())
        self.assertFalse(self.volume.exists())

    def test_the_next_deploy_leaves_the_new_container_alone(self) -> None:
        self.old_container(contact=None, mounts=f"{OTHER_MOUNT}{DATABASE.parent}\n")
        _write_contact(self.on_volume, "Grace")

        self.assert_untouched(self.run_script())
        self.assertEqual(_contacts(self.on_volume), ["Grace"])


if __name__ == "__main__":
    unittest.main()
