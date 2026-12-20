from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module(
    "roles.web-app-nextcloud.tests.unit.python.test_user_oidc_provider"
)
registration_block = _unit.registration_block


class TestUserOidcProvider(unittest.TestCase):
    def test_the_registration_is_one_idempotent_upsert(self) -> None:
        block = registration_block()
        _, lookup, upsert = block["block"]
        self.assertTrue(
            upsert["ansible.builtin.shell"]["cmd"].endswith(
                " >&2 && " + lookup["ansible.builtin.command"]["cmd"]
            )
        )


if __name__ == "__main__":
    unittest.main()
