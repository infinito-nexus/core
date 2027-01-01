# covers: utils/kubernetes/backup/run.py utils/kubernetes/backup/selection.py utils/kubernetes/backup/workloads.py

from __future__ import annotations

import inspect
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from utils.kubernetes.backup import run
from utils.kubernetes.backup.errors import BackupError, LostError
from utils.kubernetes.backup.run import LOST, STRAY, Backup
from utils.kubernetes.backup.selection import (
    BY_META,
    BY_SERVICE,
    left_out,
    to_stop,
)
from utils.kubernetes.backup.settings import App, Database
from utils.recovery.layout import MANIFEST_SCHEMA

from ._case import workload

DATABASE = Database("database", "postgres", "database")


class TestLeftOut(unittest.TestCase):
    def test_a_claim_is_saved_unless_its_role_says_otherwise(self) -> None:
        workloads = [
            workload("web", "data", "shared"),
            workload("cache", "keys", "shared"),
        ]
        for app, claim, why in (
            (App("role"), "data", ""),
            (App("role", left_out=frozenset({"data"})), "data", BY_META),
            (App("role", unsaved=frozenset({"cache"})), "keys", BY_SERVICE),
            (App("role", unsaved=frozenset({"cache"})), "shared", ""),
            (App("role", unsaved=frozenset({"cache"})), "nobody-mounts-it", ""),
        ):
            with self.subTest(app=app, claim=claim):
                self.assertEqual(left_out(app, claim, workloads), why)

    def test_the_volume_of_an_instance_goes_with_its_service(self) -> None:
        cache = App("role", unsaved=frozenset({"cache"}))
        self.assertEqual(BY_SERVICE, left_out(cache, "data-cache-0", [], "cache"))
        self.assertEqual("", left_out(cache, "data-store-0", [], "store"))


class TestToStop(unittest.TestCase):
    def test_the_whole_app_stops_but_not_its_database(self) -> None:
        workloads = [
            workload("web", "data"),
            workload("worker"),
            workload("cache", "keys"),
            workload("database", "database"),
        ]
        for running, claims, names in (
            ((), ["data"], ["web", "worker", "cache"]),
            (("cache",), ["data", "keys"], ["web", "worker"]),
            (("cache",), ["keys"], []),
            ((), [], []),
            ((), ["nobody-mounts-it"], []),
        ):
            with self.subTest(running=running, claims=claims):
                app = App("role", running=frozenset(running), databases=(DATABASE,))
                stopped = to_stop(app, claims, workloads)
                self.assertEqual([item["metadata"]["name"] for item in stopped], names)


class TestSavedBefore(unittest.TestCase):
    def test_the_newest_backup_that_knows_a_claim_says_what_became_of_it(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        generations = [folder / name for name in "4321"]
        losses = {"role/lost": LOST, "role/twice": "no room"}
        on_purpose = {"role/purpose": BY_META, "role/never": BY_META}
        for name, saved, document in (
            ("1", ("back", "lost", "purpose", "twice"), {}),
            ("2", ("back",), {"failed": losses, "left_out": on_purpose}),
            ("3", ("other",), None),
            ("4", (), {"failed": {"role": "it did not stop"}}),
        ):
            for claim in saved:
                (folder / name / "role" / claim).mkdir(parents=True)
            (folder / name).mkdir(exist_ok=True)
            if document is not None:
                text = json.dumps({"schema": MANIFEST_SCHEMA, **document})
                (folder / name / "manifest.json").write_text(text)
        repository = SimpleNamespace(generations=lambda: generations)
        backup = Backup(None, None, SimpleNamespace(repository=repository), print)
        self.assertEqual(
            backup.saved_before("role"),
            {
                "back": "",
                "lost": LOST,
                "other": "",
                "purpose": BY_META,
                "twice": "no room",
            },
        )
        self.assertEqual(backup.saved_before("rol"), {})


class TestStrays(unittest.TestCase):
    def test_an_app_that_left_the_inventory_fails_one_backup(self) -> None:
        older = Path(self.enterContext(tempfile.TemporaryDirectory()))
        document = {
            "schema": MANIFEST_SCHEMA,
            "volumes": {"kept/data": {}, "new/data": {}, "gone/data": {}},
            "left_out": {"told-before/data": BY_META, "told": STRAY},
            "failed": {"lost/data": "no room", "silent": "no answer"},
        }
        (older / "manifest.json").write_text(json.dumps(document))
        answers = {
            "new": True,
            "gone": False,
            "told": True,
            "told-before": True,
            "lost": LostError("the cluster has another one"),
            "silent": BackupError("no answer"),
        }

        def has_namespace(role: str) -> bool:
            if isinstance(answers[role], BackupError):
                raise answers[role]
            return answers[role]

        cluster = SimpleNamespace(has_namespace=has_namespace)
        generation = SimpleNamespace(
            repository=SimpleNamespace(generations=lambda: [older]),
            failed={},
            left_out={},
        )
        said: list[str] = []
        settings = SimpleNamespace(apps=[App("kept")])
        Backup(cluster, settings, generation, said.append).strays()
        self.assertEqual(generation.left_out, {"told": STRAY})
        self.assertEqual(
            generation.failed,
            {"new": STRAY, "silent": "no answer", "told-before": STRAY},
        )
        self.assertIn("dropped lost", said[0])

    def test_no_local_name_hides_one_of_the_module(self) -> None:
        for name, function in inspect.getmembers(Backup, inspect.isfunction):
            with self.subTest(method=name):
                hidden = vars(run).keys() & {*function.__code__.co_varnames}
                self.assertEqual(hidden, set())


if __name__ == "__main__":
    unittest.main()
