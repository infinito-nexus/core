from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_RBAC, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-zammad"
VARS = ROLE / ROLE_FILE_VARS_MAIN
RBAC = ROLE / ROLE_FILE_META_RBAC
NATIVE = ROLE / "files/ruby/apply/administrator.rb"
GRANTS_KEY = "ZAMMAD_RBAC_ROLE_GRANTS"
ADMIN_ROLE = "administrator"
MACHINE_ROLES = {"mcp"}


def native_administrator_roles() -> list[str]:
    """Read the Zammad roles the password path grants the platform administrator.

    Returns:
        The role names of ``Role.where(name: %w[...])`` in ``administrator.rb``.
    """
    match = re.search(r"Role\.where\(name:\s*%w\[([^\]]*)\]\)", read_text(str(NATIVE)))
    if not match:
        raise AssertionError(
            f"{NATIVE} no longer grants its roles through Role.where(name: %w[...])"
        )
    return match.group(1).split()


def role_vars() -> dict:
    return load_yaml_str(read_text(str(VARS)))


def declared_rbac_roles() -> set[str]:
    return set(load_yaml_str(read_text(str(RBAC)))["roles"])


class TestOidcGroupRoleMap(unittest.TestCase):
    def test_the_administrator_group_grants_what_the_password_path_grants(self) -> None:
        self.assertCountEqual(
            role_vars()[GRANTS_KEY][ADMIN_ROLE],
            native_administrator_roles(),
            "Zammad's Admin role carries no ticket permission: an administrator who "
            "arrives through the identity provider and is not also an Agent loses the "
            "dashboard, the overviews and every ticket, while the same account signing "
            f"in with its password keeps them, because {NATIVE} grants Admin and Agent "
            "together",
        )

    def test_every_rbac_role_a_person_can_hold_has_a_grant(self) -> None:
        self.assertEqual(
            declared_rbac_roles() - MACHINE_ROLES,
            set(role_vars()[GRANTS_KEY]),
            f"{RBAC} declares the RBAC roles this application hands out, and every one of "
            f"them that a person can hold needs a grant in {GRANTS_KEY}. An RBAC role "
            "without a grant maps to nothing, falls through to the Customer default and "
            f"demotes that account on every sign-in. {sorted(MACHINE_ROLES)} is excluded "
            "because the MCP agent is a password account converged by "
            "files/ruby/apply/mcp_bot.rb, never an account that arrives through the "
            "identity provider",
        )


if __name__ == "__main__":
    unittest.main()
