from __future__ import annotations

import re
import unittest
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_FORMS, ROLE_FILE_VARS_MAIN

if TYPE_CHECKING:
    from pathlib import Path

ROLE = PROJECT_ROOT / "roles" / "web-app-odoo"
TASKS = ROLE / "tasks"
SQL = ROLE / "files" / "sql"
PROVIDER_SQL = (
    SQL / "oidc" / "update" / "keycloak-provider.sql",
    SQL / "oidc" / "insert" / "keycloak-provider.sql",
)
NAMED_ARG = re.compile(r"%\((\w+)\)s")
JSON_KEY = re.compile(r"^\s*'(\w+)',", re.MULTILINE)
LDAP_SQL = (
    SQL / "update" / "res-company-ldap.sql",
    SQL / "insert-res-company-ldap.sql",
)
LDAP_READ = SQL / "select" / "res_company_ldap" / "fields.sql"
PROVIDER_READ = SQL / "oidc" / "select" / "keycloak" / "provider" / "fields.sql"
STORAGE_SQL = SQL / "objstore" / "upsert-fs-storage.sql"
STORAGE_READ = SQL / "objstore" / "select-fs-storage-fields.sql"


def _yaml(path: Path):
    return load_yaml_str(read_text(str(path)))


def _forms() -> dict:
    return _yaml(ROLE / ROLE_FILE_META_FORMS)


def _sql_args(path: Path) -> set[str]:
    return set(NAMED_ARG.findall(read_text(str(path))))


class TestTheFormsMapTheLoginMethods(unittest.TestCase):
    def test_the_provider_form_holds_exactly_the_columns_the_role_writes(self) -> None:
        fields = set(_forms()["oauth_provider"]["fields"])
        for path in PROVIDER_SQL:
            with self.subTest(sql=path.name):
                self.assertEqual(fields, _sql_args(path))
        read = read_text(str(PROVIDER_READ))
        self.assertEqual(fields, set(JSON_KEY.findall(read)))

    def test_the_settings_read_returns_exactly_the_declared_fields(self) -> None:
        read = read_text(str(SQL / "select" / "managed-settings.sql"))
        declared = {
            key
            for form in ("general", "base_url", "base_url_freeze")
            for key in [form, *_forms()[form]["fields"]]
        }
        self.assertEqual(declared, set(JSON_KEY.findall(read)))


class TestTheDirectoryAndStorageForms(unittest.TestCase):
    def test_the_reads_return_exactly_the_declared_fields(self) -> None:
        for form, read in (
            ("ldap_directory", LDAP_READ),
            ("attachment_storage", STORAGE_READ),
        ):
            with self.subTest(form=form):
                self.assertEqual(
                    set(_forms()[form]["fields"]),
                    set(JSON_KEY.findall(read_text(str(read)))),
                )

    def test_the_writes_take_every_declared_field_and_no_secret(self) -> None:
        vars_main = _yaml(ROLE / ROLE_FILE_VARS_MAIN)
        config = set(vars_main["ODOO_LDAP_CONFIG"])
        fields = set(_forms()["ldap_directory"]["fields"])
        self.assertEqual(set(), fields & config)
        for path in LDAP_SQL:
            with self.subTest(sql=path.name):
                self.assertLessEqual(fields, _sql_args(path))
                self.assertLessEqual(_sql_args(path), fields | config)
        storage = set(_forms()["attachment_storage"]["fields"])
        self.assertLessEqual(storage, _sql_args(STORAGE_SQL))
        for form in ("ldap_directory", "attachment_storage"):
            for field in _forms()[form]["fields"]:
                with self.subTest(form=form, field=field):
                    self.assertNotRegex(field, "password|secret|key|bind")


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def test_the_report_runs_before_every_write(self) -> None:
        steps = [
            task.get("include_tasks") for task in _yaml(TASKS / "01_manager_ops.yml")
        ]
        report = steps.index("utils/settings_drift.yml")
        self.assertLess(report, steps.index("05_oidc.yml"))
        self.assertLess(report, steps.index("06_ldap.yml"))
        self.assertLess(report, steps.index("08_login_methods.yml"))


if __name__ == "__main__":
    unittest.main()
