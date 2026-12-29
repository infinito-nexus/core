# covers: utils/kubernetes/backup/run.py utils/kubernetes/backup/workloads.py

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from utils.kubernetes.backup.run import (
    BY_META,
    BY_SERVICE,
    LOST,
    Backup,
    left_out,
    to_stop,
)
from utils.kubernetes.backup.settings import App, Database
from utils.recovery.layout import MANIFEST_SCHEMA

DATABASE = Database("database", "postgres", "database")


def workload(name: str, *claims: str) -> dict[str, Any]:
    return {
        "metadata": {"name": name},
        "spec": {
            "template": {
                "spec": {
                    "containers": [
                        {"name": name, "volumeMounts": [{"name": c} for c in claims]}
                    ],
                    "volumes": [
                        {"name": c, "persistentVolumeClaim": {"claimName": c}}
                        for c in claims
                    ],
                }
            }
        },
    }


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


if __name__ == "__main__":
    unittest.main()
