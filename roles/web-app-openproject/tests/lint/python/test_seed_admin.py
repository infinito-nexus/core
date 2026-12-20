from __future__ import annotations

import importlib
import re
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SECRETS

_unit = importlib.import_module(
    "roles.web-app-openproject.tests.unit.python.test_seed_admin"
)
ENV = _unit.ENV
seed_settings = _unit.seed_settings
SECRETS = _unit.ROLE / ROLE_FILE_META_SECRETS

CREDENTIAL = re.compile(
    r"\{\{ lookup\('config', application_id, "
    r"'secrets\.credentials\.(?P<name>\w+)'\) \| dotenv_quote \}\}"
)


class TestSeedAdmin(unittest.TestCase):
    def setUp(self):
        self.settings = seed_settings(read_text(str(ENV)))

    def test_the_seeded_admin_never_gets_the_published_password(self):
        match = CREDENTIAL.fullmatch(self.settings.get("seed_admin_user_password", ""))
        self.assertIsNotNone(
            match,
            "without a stored credential the seeder creates admin with the published "
            "password admin",
        )
        declared = load_yaml_any(str(SECRETS))["credentials"]
        self.assertEqual(declared[match["name"]]["algorithm"], "sha256")

    def test_the_checks_catch_a_lock_and_the_published_password(self):
        planted = seed_settings(
            "OPENPROJECT_SEED_ADMIN_USER_LOCKED=true\n"
            "OPENPROJECT_SEED__ADMIN__USER__PASSWORD=admin\n"
        )
        self.assertEqual(planted["seed_admin_user_locked"], "true")
        self.assertIsNone(CREDENTIAL.fullmatch(planted["seed_admin_user_password"]))


if __name__ == "__main__":
    unittest.main()
