# covers: roles/svc-db-openldap/** roles/svc-db-openldap/tests/unit/*/**

from __future__ import annotations

import re
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from . import PROJECT_ROOT

TEMPLATE = "roles/svc-db-openldap/templates/ldif/configuration/07_access.ldif.j2"
BIND_DN = "cn=administrator,dc=example,dc=org"
EDITOR_GROUP = "cn=web-app-lam-administrator,ou=roles,dc=example,dc=org"
BACKEND_DN = "olcDatabase={1}mdb,cn=config"
RANK = {"none": 0, "auth": 1, "read": 2, "write": 3, "manage": 4}


def rules() -> list[tuple[str, list[tuple[str, str]]]]:
    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    rendered = env.get_template(TEMPLATE).render(
        OPENLDAP_DATA_BACKEND_DN=BACKEND_DN,
        OPENLDAP_BIND_DN=BIND_DN,
        OPENLDAP_DIRECTORY_EDITOR_GROUP_DNS=[EDITOR_GROUP],
    )
    parsed = []
    for line in rendered.splitlines():
        match = re.match(r"olcAccess: \{(\d+)\}to (\S+) (.*)$", line)
        if not match:
            continue
        grants = re.findall(r'by (\S+?(?:="[^"]*")?) (\w+)', match.group(3))
        parsed.append((int(match.group(1)), match.group(2), grants))
    in_order = sorted(parsed, key=lambda rule: rule[0])
    return [(target, grants) for _, target, grants in in_order]


def access(target: str, who: str) -> int:
    """
    Args:
        target: the olcAccess target, for example "*" or "attrs=userPassword".
        who: "anonymous", "users", "bind", "editor" or "self".

    Returns:
        The RANK of the first matching clause of the first rule that covers
        target. A rule for everything covers every target.
    """
    clauses = {
        "anonymous": {"anonymous", "*"},
        "users": {"users", "*"},
        "bind": {f'dn.exact="{BIND_DN}"', "users", "*"},
        "editor": {f'group.exact="{EDITOR_GROUP}"', "users", "*"},
        "self": {"self", "users", "*"},
    }[who]
    for rule_target, grants in rules():
        if rule_target not in (target, "*"):
            continue
        for clause, level in grants:
            if clause in clauses:
                return RANK[level]
        return 0
    return 0


class TestAnonymousCannotReadTheDirectory(unittest.TestCase):
    def test_anonymous_gets_no_read_on_ordinary_entries(self):
        self.assertLess(access("*", "anonymous"), RANK["read"])

    def test_anonymous_can_still_authenticate_against_the_password(self):
        self.assertEqual(access("attrs=userPassword", "anonymous"), RANK["auth"])

    def test_anonymous_cannot_read_the_password(self):
        self.assertLess(access("attrs=userPassword", "anonymous"), RANK["read"])


class TestAuthenticatedConsumersKeepWorking(unittest.TestCase):
    def test_a_bound_service_account_reads_every_entry(self):
        self.assertGreaterEqual(access("*", "users"), RANK["read"])

    def test_the_bind_dn_manages_every_entry(self):
        self.assertEqual(access("*", "bind"), RANK["manage"])

    def test_directory_editor_groups_write(self):
        self.assertEqual(access("*", "editor"), RANK["write"])

    def test_users_change_their_own_password(self):
        self.assertEqual(access("attrs=userPassword", "self"), RANK["write"])


if __name__ == "__main__":
    unittest.main()
