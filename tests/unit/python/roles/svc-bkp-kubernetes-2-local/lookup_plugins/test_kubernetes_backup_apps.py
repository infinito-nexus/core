# covers: roles/svc-bkp-kubernetes-2-local/lookup_plugins/kubernetes_backup_apps.py utils/roles/applications/services/database.py utils/kubernetes/model.py
from __future__ import annotations

import importlib.util
import unittest

from utils.kubernetes.backup.settings import App, Database

from . import PROJECT_ROOT

PLUGIN = (
    PROJECT_ROOT
    / "roles/svc-bkp-kubernetes-2-local/lookup_plugins/kubernetes_backup_apps.py"
)
_SPEC = importlib.util.spec_from_file_location("kubernetes_backup_apps", PLUGIN)
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)

ROLE = "web-app-demo"


class TestBackupApp(unittest.TestCase):
    def app(self, services: dict, volumes: dict | None = None) -> dict:
        applications = {ROLE: {"services": services, "volumes": volumes}}
        return _MOD.backup_app(applications, ROLE)

    def test_a_plain_role_saves_everything_and_stops_for_it(self) -> None:
        self.assertEqual(
            self.app({"demo": {}}, {"data": {"name": "demo_data"}}),
            {"left_out": [], "unsaved": [], "running": [], "databases": []},
        )

    def test_what_a_role_declares_gets_the_names_of_the_cluster(self) -> None:
        found = self.app(
            {
                "demo_cache": {"backup": {"disabled": True}},
                "demo_web": {"backup": {"stop_required": False}},
                "demo_stops": {"backup": {"stop_required": True, "disabled": False}},
            },
            {
                "big_cache": {"backup": False},
                "data": {"backup": True},
                "bare": None,
            },
        )
        self.assertEqual(found["left_out"], ["big-cache"])
        self.assertEqual(found["unsaved"], ["demo-cache"])
        self.assertEqual(found["running"], ["demo-web"])

    def test_a_database_of_its_own_is_dumped(self) -> None:
        for engine in ("postgres", "mariadb"):
            with self.subTest(engine=engine):
                found = self.app({engine: {"enabled": True, "shared": False}})
                self.assertEqual(
                    [Database(**entry) for entry in found["databases"]],
                    [Database("database", engine, "database")],
                )

    def test_a_central_database_belongs_to_another_role(self) -> None:
        found = self.app({"postgres": {"enabled": True, "shared": True}})
        self.assertEqual(found["databases"], [])

    def test_two_databases_are_refused(self) -> None:
        both = {name: {"enabled": True} for name in ("postgres", "mariadb")}
        with self.assertRaisesRegex(ValueError, "multiple direct database services"):
            self.app(both)

    def test_it_says_what_the_program_reads(self) -> None:
        self.assertEqual({*self.app({})} | {"role"}, {*App.__dataclass_fields__})


if __name__ == "__main__":
    unittest.main()
