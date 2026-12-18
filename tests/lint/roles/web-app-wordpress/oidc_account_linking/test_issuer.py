from __future__ import annotations

import importlib
import unittest

_helpers = importlib.import_module(
    "tests.unit.python.roles.web-app-wordpress.oidc_account_linking._helpers"
)
SETTINGS_CLEAR = "wp eval-file"
_index = _helpers._index
_issuer_assert = _helpers._issuer_assert
_subject_include = _helpers._subject_include
_task_running = _helpers._task_running


class TestIssuerIsTheLocalKeycloak(unittest.TestCase):
    def test_the_issuer_is_checked_before_keycloak_is_asked(self):
        self.assertLess(_index(_issuer_assert()), _index(_subject_include()))

    def test_the_issuer_is_checked_before_wordpress_is_touched(self):
        self.assertLess(_index(_issuer_assert()), _index(_task_running(SETTINGS_CLEAR)))


if __name__ == "__main__":
    unittest.main()
