from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_FORMS, ROLE_FILE_META_SERVICES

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


class TestTheFormsFileDeclaresTheAuthenticationPage(unittest.TestCase):
    def test_the_provider_form_locks_only_the_keycloak_provider(self):
        form = _forms()["oauth_provider"]
        oauth = load_yaml_any(str(SERVICES))["fider"]["oauth"]
        self.assertEqual(
            form["fields"]["client_id"]["selector"], form["record"]["selector"]
        )
        self.assertEqual([oauth["client_id"]], oauth["client_ids"])


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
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
