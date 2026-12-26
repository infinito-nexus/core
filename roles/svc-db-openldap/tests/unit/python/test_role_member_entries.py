import importlib.util
import unittest

from ansible.errors import AnsibleFilterError

from utils.cache import PROJECT_ROOT

PLUGIN = PROJECT_ROOT / "roles/svc-db-openldap/filter_plugins/ldap_user_entries.py"
KEY = "platform_administrator"
USERS_DN = "ou=users,dc=x"
ACCOUNT = f"uid=platformadmin,{USERS_DN}"
SHARED_ACCOUNT = f"uid=administrator,{USERS_DN}"
BIBER = f"uid=biber,{USERS_DN}"
ADMINISTRATORS = "cn=app-administrator,ou=roles,dc=x"
EDITORS = "cn=app-editor,ou=roles,dc=x"
STRUCTURAL = ["person", "inetOrgPerson", "posixAccount"]
LDAP = {
    "DN": {"OU": {"USERS": USERS_DN}},
    "RBAC": {"MEMBER_ATTRIBUTE": "member"},
    "USER": {"ATTRIBUTES": {"ID": "uid"}, "OBJECTS": {"STRUCTURAL": STRUCTURAL}},
}
USERS = {KEY: {"username": "platformadmin"}, "biber": {"username": "biber"}}
ROLE_ENTRIES = {
    "cn=app,ou=roles,dc=x": {"member": [ADMINISTRATORS, EDITORS]},
    ADMINISTRATORS: {"member": [BIBER, ACCOUNT]},
    EDITORS: {"member": [BIBER]},
}
OLD_GROUPS = [
    {"dn": ADMINISTRATORS, "member": BIBER},
    {"dn": EDITORS, "member": BIBER},
]


def _load():
    spec = importlib.util.spec_from_file_location("ldap_user_entries", str(PLUGIN))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _account(dn, home):
    return {
        "dn": dn,
        "objectClass": ["top", *STRUCTURAL],
        "homeDirectory": home,
    }


OWN_ENTRY = _account(ACCOUNT, "/home/platform_administrator")


class TestRoleMemberEntries(unittest.TestCase):
    def _entries(self, users, entries):
        return _load().openldap_role_member_entries(
            ROLE_ENTRIES, entries, users, KEY, LDAP
        )

    def test_only_the_groups_of_the_user_get_the_user_and_nobody_else(self):
        self.assertEqual(
            self._entries(USERS, [*OLD_GROUPS, OWN_ENTRY]),
            [{"dn": ADMINISTRATORS, "attributes": {"member": ACCOUNT}}],
        )

    def test_a_group_the_directory_does_not_hold_is_left_to_the_import(self):
        self.assertEqual(self._entries(USERS, [OLD_GROUPS[1], OWN_ENTRY]), [])

    def test_a_held_group_is_found_in_every_spelling_of_its_dn(self):
        group = {"dn": "CN=App-Administrator, ou=roles,dc=x", "member": BIBER}
        self.assertEqual(
            [entry["dn"] for entry in self._entries(USERS, [group, OWN_ENTRY])],
            [ADMINISTRATORS],
        )

    def test_a_user_without_an_entry_joins_no_group(self):
        self.assertEqual(self._entries(USERS, OLD_GROUPS), [])

    def test_an_account_the_directory_does_not_serve_joins_no_group(self):
        users = {"biber": USERS["biber"]}
        self.assertEqual(self._entries(users, [*OLD_GROUPS, OWN_ENTRY]), [])

    def test_an_entry_this_role_did_not_create_joins_no_old_and_no_new_group(self):
        strangers = {
            "from Keycloak": {
                "dn": ACCOUNT,
                "objectClass": ["person", "inetOrgPerson"],
            },
            "with every class": _account(ACCOUNT, "/home/mallory"),
            "named by its login": _account(ACCOUNT, "/home/platformadmin"),
        }
        for name, stranger in strangers.items():
            for state, groups in {"old": OLD_GROUPS, "new": []}.items():
                with self.subTest(f"{name}, {state} group"):
                    with self.assertRaises(AnsibleFilterError) as ctx:
                        self._entries(USERS, [*groups, stranger])
                    self.assertIn(ACCOUNT, str(ctx.exception))
                    self.assertIn(ADMINISTRATORS, str(ctx.exception))

    def test_an_entry_that_lacks_no_group_is_not_questioned(self):
        group = {"dn": ADMINISTRATORS, "member": [BIBER, ACCOUNT]}
        moved = _account(ACCOUNT, "/home/moved")
        self.assertEqual(self._entries(USERS, [group, moved]), [])

    def test_a_login_another_user_has_too_fails_instead_of_joining(self):
        users = {**USERS, "pia": {"username": "PlatformAdmin"}}
        with self.assertRaises(AnsibleFilterError) as ctx:
            self._entries(users, [*OLD_GROUPS, OWN_ENTRY])
        self.assertIn("pia", str(ctx.exception))

    def test_two_users_of_one_login_may_get_new_groups(self):
        users = {
            KEY: {"username": "administrator"},
            "administrator": {"username": "administrator"},
        }
        entries = _load().openldap_role_member_entries(
            {ADMINISTRATORS: {"member": [SHARED_ACCOUNT]}},
            [_account(SHARED_ACCOUNT, "/home/administrator")],
            users,
            KEY,
            LDAP,
        )
        self.assertEqual(entries, [])


if __name__ == "__main__":
    unittest.main()
