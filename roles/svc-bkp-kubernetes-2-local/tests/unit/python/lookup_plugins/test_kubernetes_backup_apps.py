# covers: roles/svc-bkp-kubernetes-2-local/lookup_plugins/kubernetes_backup_apps.py utils/roles/applications/services/database.py utils/roles/db/kubernetes.py utils/kubernetes/model.py
from __future__ import annotations

import importlib.util
import unittest

from utils.kubernetes.backup.settings import App, Central, Database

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
            {
                "left_out": [],
                "unsaved": [],
                "running": [],
                "databases": [],
                "central": [],
            },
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

    def test_a_central_database_is_dumped_where_its_engine_runs(self) -> None:
        engine = {"services": {"postgres": {"cluster": {"name": "main"}}}}
        app = {"services": {"postgres": {"enabled": True, "shared": True}}}
        found = _MOD.backup_app({ROLE: app, "svc-db-postgres": engine}, ROLE)
        self.assertEqual(found["databases"], [])
        self.assertEqual(
            [Central(**entry) for entry in found["central"]],
            [Central("svc-db-postgres", "main", "postgres", "demo")],
        )

    def test_an_engine_is_no_app_with_a_database_in_itself(self) -> None:
        service = {"enabled": True, "shared": True, "cluster": {"name": "main"}}
        engine = {"services": {"postgres": service}}
        found = _MOD.backup_app({"svc-db-postgres": engine}, "svc-db-postgres")
        self.assertEqual(([], []), (found["databases"], found["central"]))

    def test_the_one_directory_belongs_to_its_engine_and_to_no_app(self) -> None:
        service = {"enabled": True, "shared": True, "cluster": {"name": "main"}}
        engine = {"services": {"openldap": service}}
        app = {"services": {"openldap": {"enabled": True, "shared": True}}}
        known = {ROLE: app, "svc-db-openldap": engine}
        self.assertEqual([], _MOD.backup_app(known, ROLE)["central"])
        self.assertEqual(
            [Central("svc-db-openldap", "main", "openldap", "directory")],
            [
                Central(**entry)
                for entry in _MOD.backup_app(known, "svc-db-openldap")["central"]
            ],
        )

    def test_a_central_database_nobody_can_dump_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "svc-db-mariadb"):
            self.app({"mariadb": {"enabled": True, "shared": True}})

    def test_two_databases_are_refused(self) -> None:
        both = {name: {"enabled": True} for name in ("postgres", "mariadb")}
        with self.assertRaisesRegex(ValueError, "multiple direct database services"):
            self.app(both)

    def test_it_says_what_the_program_reads(self) -> None:
        self.assertEqual({*self.app({})} | {"role"}, {*App.__dataclass_fields__})


if __name__ == "__main__":
    unittest.main()
