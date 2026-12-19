from __future__ import annotations

import importlib
import unittest

_helpers = importlib.import_module(
    "tests.unit.python.roles.web-app-wordpress.oidc_account_linking._helpers"
)
ADMIN_KEYS = _helpers.ADMIN_KEYS
STORE = _helpers.STORE
_foreign_identity_guard = _helpers._foreign_identity_guard
_identity_reads = _helpers._identity_reads
_index = _helpers._index
_task_running = _helpers._task_running


class TestAdministratorCarriesNoForeignIdentity(unittest.TestCase):
    def test_the_identities_are_checked_after_the_keys_and_before_the_bind(self):
        prior, verified = _identity_reads()
        self.assertLess(_index(_task_running(ADMIN_KEYS)), _index(prior))
        self.assertLess(_index(prior), _index(_foreign_identity_guard()))
        self.assertLess(_index(_foreign_identity_guard()), _index(_task_running(STORE)))
        self.assertLess(_index(_task_running(STORE)), _index(verified))


if __name__ == "__main__":
    unittest.main()
