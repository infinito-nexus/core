from __future__ import annotations

import importlib
import unittest

from utils.cache import ROLES_DIR
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_commit = importlib.import_module(
    "roles.web-app-semaphore.tests.lint.python.test_fixture_commit"
)
credential_reads = _commit.credential_reads
fixture_scope = _commit.fixture_scope

ROLE = ROLES_DIR / "web-app-semaphore"
OPENBAO = ROLES_DIR / "web-app-openbao"


def role_vars(role):
    return load_yaml_any(str(role / ROLE_FILE_VARS_MAIN))


class TestFixtureReferences(unittest.TestCase):
    def test_the_references_var_reads_no_credential(self):
        scope = fixture_scope()
        self.assertEqual(
            credential_reads("{{ SEMAPHORE_DEPLOY_FIXTURE_REFERENCES }}", scope), []
        )

    def test_negative_control_a_value_instead_of_a_reference_is_caught(self):
        scope = fixture_scope()
        planted = {
            **scope["SEMAPHORE_DEPLOY_FIXTURE_PLATFORM_CREDENTIALS"],
            "users": ["{{ lookup('users', 'platform_administrator').password }}"],
        }
        scope = {**scope, "SEMAPHORE_DEPLOY_FIXTURE_PLATFORM_CREDENTIALS": planted}
        self.assertNotEqual(
            credential_reads("{{ SEMAPHORE_DEPLOY_FIXTURE_REFERENCES }}", scope), []
        )


class TestFixtureWriter(unittest.TestCase):
    def test_the_writer_root_lies_below_the_reader_policy(self):
        semaphore, openbao = role_vars(ROLE), role_vars(OPENBAO)
        self.assertEqual(
            semaphore["SEMAPHORE_DEPLOY_FIXTURE_BAO_MOUNT"],
            openbao["OPENBAO_PLATFORM_MOUNT"],
        )
        self.assertTrue(
            semaphore["SEMAPHORE_DEPLOY_FIXTURE_BAO_ROOT"].startswith(
                openbao["OPENBAO_FIXTURE_PREFIX"] + "/"
            )
        )
        self.assertEqual(
            semaphore["SEMAPHORE_WORKSPACES_FIXTURE_BAO_ROLE"],
            openbao["OPENBAO_FIXTURE_ROLE"],
        )


if __name__ == "__main__":
    unittest.main()
