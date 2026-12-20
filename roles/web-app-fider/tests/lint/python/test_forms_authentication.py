from __future__ import annotations

import importlib
import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_FORMS, ROLE_FILE_META_SERVICES

_unit = importlib.import_module(
    "roles.web-app-fider.tests.unit.python.test_forms_authentication"
)
DRIFT = _unit.DRIFT
OIDC = _unit.OIDC
TENANT = _unit.TENANT
UPSERT = _unit.UPSERT
WRITE_EMAIL_AUTH = _unit.WRITE_EMAIL_AUTH
_query_file = _unit._query_file
_role_path = _unit._role_path
_tasks = _unit._tasks

ROLE = PROJECT_ROOT / "roles" / "web-app-fider"
FORMS = ROLE / ROLE_FILE_META_FORMS
SERVICES = ROLE / ROLE_FILE_META_SERVICES
SQL = ROLE / "files" / "sql"
READ_PROVIDER = SQL / "select" / "oauth-provider.sql"
READ_EMAIL_AUTH = SQL / "select" / "email-auth.sql"
JSON_KEY = re.compile(r"'(\w+)',\s*\w+")
SECRET_ARG = "client_secret"


def _forms() -> dict:
    return load_yaml_any(str(FORMS))


def _fields(form: str) -> set[str]:
    return set(_forms()[form]["fields"])


def _index(tasks: list[dict], predicate) -> int:
    return next(index for index, task in enumerate(tasks) if predicate(task))


class TestTheFormsFileDeclaresTheAuthenticationPage(unittest.TestCase):
    def test_the_provider_form_locks_only_the_keycloak_provider(self):
        form = _forms()["oauth_provider"]
        oauth = load_yaml_any(str(SERVICES))["fider"]["oauth"]
        self.assertEqual(
            form["fields"]["client_id"]["selector"], form["record"]["selector"]
        )
        self.assertEqual([oauth["client_id"]], oauth["client_ids"])


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def _order(self, path, read: str, write: str) -> None:
        tasks = _tasks(path)
        first = _index(tasks, lambda task: _query_file(task).endswith(read))
        report = _index(
            tasks,
            lambda task: DRIFT in str(task.get("ansible.builtin.include_tasks", "")),
        )
        last = _index(tasks, lambda task: _query_file(task).endswith(write))
        self.assertLess(first, report)
        self.assertLess(report, last)

    def test_the_email_switch_is_read_and_reported_before_the_write(self):
        self._order(TENANT, _role_path(READ_EMAIL_AUTH), _role_path(WRITE_EMAIL_AUTH))

    def test_the_provider_is_read_and_reported_before_the_upsert(self):
        self._order(OIDC, _role_path(READ_PROVIDER), _role_path(UPSERT))

    def test_each_read_selects_exactly_the_fields_of_its_form(self):
        for path, form in (
            (READ_EMAIL_AUTH, "authentication"),
            (READ_PROVIDER, "oauth_provider"),
        ):
            with self.subTest(form=form):
                text = read_text(str(path))
                self.assertEqual(_fields(form), set(JSON_KEY.findall(text)))
                self.assertNotIn(SECRET_ARG, text)


if __name__ == "__main__":
    unittest.main()
