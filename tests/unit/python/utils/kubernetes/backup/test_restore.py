# covers: utils/kubernetes/backup/restore.py utils/kubernetes/backup/copies.py
from __future__ import annotations

import gzip
import hashlib
import inspect
import json
import unittest
import unittest.mock as mock
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

from utils.kubernetes.backup import copies, restore
from utils.kubernetes.backup.content import CLOSING, dump_path
from utils.kubernetes.backup.errors import BackupError, LostError
from utils.kubernetes.backup.helper import Volume
from utils.kubernetes.backup.settings import App, Database
from utils.kubernetes.backup.workloads import RESTORE_MARK
from utils.recovery.layout import FILES_DIR, MANIFEST_FILE, MANIFEST_SCHEMA

from ._case import ScratchCase, workload

DATABASE = Database("database", "postgres", "database")
TEXT = "data"
WHOLE = CLOSING["postgres"]
STEPS = ("stop", "start", "await_ready", "restore_files", "restore_database")


class _Cluster:
    """
    Args:
        apps: each deployed role with its claims and its Deployments. None for
            a role the cluster lost.
    """

    def __init__(self, **apps: tuple[list[str], list[dict[str, Any]]] | None) -> None:
        self.apps = apps

    def has_namespace(self, role: str) -> bool:
        if role in self.apps and self.apps[role] is None:
            raise LostError("lost")
        return role in self.apps

    def listed(self, role: str, kind: str) -> list[dict[str, Any]]:
        claims, workloads = self.apps[role]
        if kind == "deployments":
            return workloads
        return [{"metadata": {"name": claim}} for claim in claims]


class RestoreCase(ScratchCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.folder = self.scratch / "20260101000000"
        self.folder.mkdir()
        self.said: list[str] = []
        self.settings = SimpleNamespace(
            apps=(App("one"), App("two")),
            backups=str(self.scratch),
            repository="cluster",
            reserve_percent=0,
            start_seconds=1,
        )

    def files(self, role: str, claim: str) -> dict[str, int]:
        """
        Args:
            role: the role id.
            claim: a claim that gets one saved file.

        Returns:
            What the manifest says about it.
        """
        source = self.folder / role / claim / FILES_DIR
        source.mkdir(parents=True)
        (source / "file").write_text(TEXT)
        return {"files": 1, "bytes": len(TEXT), "linked": 0}

    def dump(self, role: str, text: bytes, database: Database) -> dict[str, Any]:
        """
        Args:
            role: the role id.
            text: the SQL that the database was saved with.
            database: the database.

        Returns:
            What the manifest says about it.
        """
        path = dump_path(self.folder, role, database)
        path.parent.mkdir(parents=True)
        path.write_bytes(gzip.compress(text))
        return {"dumped": True, "engine": database.engine, "bytes": len(text)}

    def restore(
        self,
        cluster: _Cluster,
        volumes: dict[str, Any],
        **document: dict[str, str],
    ) -> restore.Restore:
        """
        Args:
            cluster: the stand-in of the cluster.
            volumes: what the manifest says was saved.
            document: ``failed`` and ``left_out`` of the manifest.
        """
        written = {"failed": {}, "left_out": {}, **document}
        text = json.dumps({"schema": MANIFEST_SCHEMA, "volumes": volumes, **written})
        (self.folder / MANIFEST_FILE).write_text(text)
        return restore.Restore(cluster, self.settings, self.folder, self.said.append)


class TestRead(RestoreCase):
    def test_only_a_finished_backup_is_read(self) -> None:
        for text in (
            None,
            "{",
            json.dumps({"schema": MANIFEST_SCHEMA, "volumes": {}}),
            json.dumps({"schema": "another", "volumes": {"one/data": {}}}),
        ):
            with self.subTest(text=text):
                if text is not None:
                    (self.folder / MANIFEST_FILE).write_text(text)
                with self.assertRaisesRegex(BackupError, str(self.folder)):
                    restore.Restore(None, self.settings, self.folder, print)

    def test_a_folder_that_others_may_fill_is_refused(self) -> None:
        self.folder.chmod(0o770)
        with self.assertRaisesRegex(BackupError, "may fill it"):
            self.restore(_Cluster(), {"one/data": {}})


class TestCopyOf(RestoreCase):
    def test_a_complete_copy_is_found(self) -> None:
        app = App("one", databases=(DATABASE,))
        copy = copies.copy_of(self.folder, app, "data", self.files("one", "data"))
        self.assertEqual(copy.source, self.folder / "one" / "data" / FILES_DIR)
        self.assertEqual(copy.digest, "")
        copy = copies.copy_of(
            self.folder, app, "database", self.dump("one", WHOLE, DATABASE)
        )
        self.assertEqual(copy.source, dump_path(self.folder, "one", DATABASE))
        self.assertRegex(copy.digest, "^[0-9a-f]{64}$")

    def test_a_copy_that_lost_a_part_is_refused(self) -> None:
        app = App("one", databases=(DATABASE,))
        files, dump = self.files("one", "data"), self.dump("one", b"no end", DATABASE)
        for claim, saved, why in (
            ("gone", files, "is missing"),
            ("data", {**files, "files": 2}, "were saved"),
            ("data", {**files, "bytes": 1}, "were saved"),
            ("database", dump, "has no end"),
        ):
            with (
                self.subTest(claim=claim, why=why),
                self.assertRaisesRegex(BackupError, why),
            ):
                copies.copy_of(self.folder, app, claim, saved)

    def test_the_files_of_a_database_are_no_dump(self) -> None:
        saved = self.files("one", "database")
        app = App("one", databases=(DATABASE,))
        with self.assertRaisesRegex(BackupError, "is missing"):
            copies.copy_of(self.folder, app, "database", saved)


class TestPlan(RestoreCase):
    def test_every_saved_role_comes_back_unless_some_are_named(self) -> None:
        saved = {"two/data": {"files": 2}, "one/b": {}, "one/a": {}}
        work = self.restore(_Cluster(), saved)
        for wanted, found in (
            ([], {"one": {"a": {}, "b": {}}, "two": {"data": {"files": 2}}}),
            (["two", "two"], {"two": {"data": {"files": 2}}}),
        ):
            with self.subTest(wanted=wanted):
                chosen = work.chosen(wanted)
                self.assertEqual({app.role: given for app, given in chosen}, found)
                self.assertEqual(len(chosen), len(found))

    def test_a_role_that_one_side_does_not_know_is_refused(self) -> None:
        work = self.restore(_Cluster(), {"one/data": {}, "old/data": {}})
        for wanted, why in (
            (["two"], "holds nothing of two"),
            (["old"], "the inventory has no old"),
            ([], "the inventory has no old"),
        ):
            with self.subTest(wanted=wanted), self.assertRaisesRegex(BackupError, why):
                work.chosen(wanted)

    def test_what_the_backup_lacks_has_to_be_accepted(self) -> None:
        work = self.restore(
            _Cluster(one=(["data"], []), two=(["back"], [])),
            {"one/data": {}, "two/data": {}},
            failed={"two/broken": "no room"},
            left_out={
                "two/back": restore.LOST,
                "two/gone": restore.LOST,
                "two/purpose": "its role says so",
            },
        )
        self.assertEqual(work.lacking([]), ["two/back", "two/broken"])
        self.assertEqual(work.lacking(["one"]), [])
        self.assertEqual(len(work.plan(["one"], is_incomplete_enough=False)), 1)
        self.assertEqual(len(work.plan([], is_incomplete_enough=True)), 2)
        with self.assertRaisesRegex(BackupError, "two/back, two/broken; take"):
            work.plan([], is_incomplete_enough=False)

    def test_a_lost_volume_is_back_when_something_waits_for_it(self) -> None:
        cluster = _Cluster(
            held=(["data"], []), waiting=([], [workload("web", "data")]), lost=None
        )
        work = self.restore(cluster, {"one/data": {}})
        for role, is_back in (
            ("held", True),
            ("waiting", True),
            ("lost", False),
            ("never-deployed", False),
        ):
            with self.subTest(role=role):
                self.assertIs(work.is_back(f"{role}/data"), is_back)
                self.assertFalse(work.is_back(f"{role}/other"))


class TestPlaced(RestoreCase):
    def placed(
        self,
        held: list[str],
        *,
        mounts: tuple[str, ...] = (),
        saved: tuple[str, ...],
        app: App | None = None,
        is_incomplete_enough: bool = False,
        **document: dict[str, str],
    ) -> list[str]:
        """
        Args:
            held: the claims the cluster has.
            mounts: the claims its one Deployment mounts.
            saved: the claims the backup holds.
            app: the role, one without a database when it is left out.
            is_incomplete_enough: whether a claim may stay in the backup.
            document: ``failed`` and ``left_out`` of the manifest.

        Returns:
            The claims that are brought back.
        """
        workloads = [workload("web", *mounts)]
        volumes = {f"one/{claim}": {} for claim in saved}
        work = self.restore(_Cluster(one=(held, workloads)), volumes, **document)
        return sorted(
            work.placed(
                app or App("one"),
                {claim: {} for claim in saved},
                workloads,
                is_incomplete_enough=is_incomplete_enough,
            )
        )

    def test_a_volume_without_a_place_is_refused(self) -> None:
        with_database = App("one", databases=(DATABASE,))
        saved = ("data", "old")
        for given, why in (
            (
                {"held": ["data", "old"], "mounts": ("new",), "saved": saved},
                "no volume new; deploy",
            ),
            ({"held": ["other"], "saved": saved}, "none of the saved volumes"),
            (
                {"held": ["data"], "saved": saved},
                "no volume old, and none of its services",
            ),
            (
                {
                    "held": ["data"],
                    "saved": ("data", "database"),
                    "app": with_database,
                    "is_incomplete_enough": True,
                },
                "no volume database; deploy",
            ),
        ):
            with self.subTest(given=given), self.assertRaisesRegex(BackupError, why):
                self.placed(**given)

    def test_what_only_one_side_holds_is_named(self) -> None:
        found = self.placed(
            ["data", "new", "broken", "back"],
            saved=("data", "old"),
            is_incomplete_enough=True,
            failed={"one/broken": "no room"},
            left_out={"one/back": restore.LOST},
        )
        self.assertEqual(found, ["data"])
        self.assertEqual(
            self.said,
            [
                "not in the cluster, so it stays in the backup: one/old",
                "not in this backup, so it stays as it is: one/new",
            ],
        )


class TestApp(RestoreCase):
    def setUp(self) -> None:
        super().setUp()
        self.steps = mock.Mock()
        self.signatures = {
            name: inspect.signature(getattr(restore, name)) for name in STEPS
        }
        for name in STEPS:
            step = getattr(self.steps, name)
            self.enterContext(mock.patch.object(restore, name, step))
        repository = SimpleNamespace(locked=nullcontext)
        self.enterContext(
            mock.patch.object(restore, "repository_of", return_value=repository)
        )

    def called(self) -> list[str]:
        return [call[0] for call in self.steps.mock_calls]

    def given(self, step: str, *names: str) -> list[tuple[Any, ...]]:
        """
        Args:
            step: one of ``STEPS``.
            names: parameters of it.

        Returns:
            What each call hands over for them, bound the way the step binds it.
        """
        calls = getattr(self.steps, step).call_args_list
        bound = [
            self.signatures[step].bind(*call.args, **call.kwargs).arguments
            for call in calls
        ]
        return [tuple(item[name] for name in names) for item in bound]

    def test_the_app_stands_still_and_its_database_answers(self) -> None:
        workloads = [workload("web", "data"), workload("database", "database")]
        cluster = _Cluster(one=(["data", "database"], workloads))
        app = App("one", databases=(DATABASE,))
        saved = {
            "data": self.files("one", "data"),
            "database": self.dump("one", WHOLE, DATABASE),
        }
        work = self.restore(cluster, {f"one/{claim}": saved[claim] for claim in saved})
        work.app(app, saved, is_incomplete_enough=False)
        self.assertEqual(
            self.called(),
            ["stop", "restore_files", "await_ready", "restore_database", "start"],
        )
        (_, role, stopped, mark, _) = self.steps.stop.call_args.args
        self.assertEqual((role, stopped, mark), ("one", workloads[:1], RESTORE_MARK))
        self.assertEqual(self.steps.start.call_args.args[2], RESTORE_MARK)
        self.assertEqual(self.said, ["restored one/data", "restored one/database"])

    def test_each_copy_goes_back_to_where_it_was_saved(self) -> None:
        databases = (
            Database("ledger", "postgres", "ledger-files"),
            Database("people", "mariadb", "people-files"),
        )
        texts = [
            f"-- {item.service}\n".encode() + CLOSING[item.engine] for item in databases
        ]
        app = App("one", databases=databases)
        files = ("data", "pictures")
        saved = {claim: self.files("one", claim) for claim in files}
        saved |= {
            item.claim: self.dump("one", text, item)
            for item, text in zip(databases, texts, strict=True)
        }
        web = workload("web", *files)
        kept = [workload(item.service, item.claim) for item in databases]
        cluster = _Cluster(one=(list(saved), [web, *kept]))
        work = self.restore(cluster, {f"one/{claim}": saved[claim] for claim in saved})
        work.app(app, saved, is_incomplete_enough=False)
        self.assertEqual(
            [
                (work.folder / "one" / claim / FILES_DIR, Volume("one", claim, [web]))
                for claim in files
            ],
            self.given("restore_files", "source", "volume"),
        )
        self.assertEqual(
            [
                (
                    dump_path(work.folder, "one", item),
                    hashlib.sha256(text).hexdigest(),
                    "one",
                    item,
                )
                for item, text in zip(databases, texts, strict=True)
            ],
            self.given("restore_database", "path", "digest", "role", "database"),
        )
        self.assertEqual(
            [("one", item.service) for item in databases],
            self.given("await_ready", "namespace", "name"),
        )
        self.assertEqual({cluster}, {call.args[0] for call in self.steps.mock_calls})
        self.assertEqual(
            [(work.settings,)] * len(files), self.given("restore_files", "settings")
        )
        for step in ("stop", "await_ready", "start"):
            waits = set(self.given(step, "seconds"))
            self.assertEqual({(work.settings.start_seconds,)}, waits, step)

    def test_nothing_stops_for_a_copy_that_is_not_complete(self) -> None:
        cluster = _Cluster(one=(["data"], [workload("web", "data")]))
        saved = {"data": {**self.files("one", "data"), "files": 2}}
        work = self.restore(cluster, {"one/data": saved["data"]})
        with self.assertRaisesRegex(BackupError, "were saved"):
            work.app(App("one"), saved, is_incomplete_enough=False)
        with self.assertRaisesRegex(BackupError, "two is not deployed"):
            work.app(App("two"), saved, is_incomplete_enough=False)
        self.assertEqual(self.called(), [])

    def test_an_app_with_half_of_its_data_stays_stopped(self) -> None:
        apps = {role: (["data"], [workload("web", "data")]) for role in ("one", "two")}
        saved = {f"{role}/data": self.files(role, "data") for role in apps}
        work = self.restore(_Cluster(**apps), saved)
        self.steps.restore_files.side_effect = [BackupError("no room"), None]
        with self.assertRaisesRegex(BackupError, "^not restored: one; see above$"):
            work.run([], is_incomplete_enough=False)
        self.assertEqual(
            self.called(), ["stop", "restore_files", "stop", "restore_files", "start"]
        )
        self.assertEqual(self.steps.start.call_args.args[1], "two")
        self.assertEqual(self.said, ["FAILED one: no room", "restored two/data"])


if __name__ == "__main__":
    unittest.main()
