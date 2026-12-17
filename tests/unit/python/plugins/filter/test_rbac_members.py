# covers: plugins/__init__.py plugins/filter/__init__.py plugins/filter/ldap/__init__.py plugins/filter/ldap/full_name.py plugins/filter/rbac/members.py utils/__init__.py utils/roles/__init__.py utils/roles/rbac/__init__.py utils/roles/rbac/scoped.py
"""Unit tests for ``plugins/filter/rbac/members.py``."""

import importlib
import unittest

_module = importlib.import_module("plugins.filter.rbac.members")
rbac_members = _module.rbac_members
rbac_users = _module.rbac_users
rbac_ldap_members = _module.rbac_ldap_members

APP = "web-app-gitlab"
ATTRIBUTES = ("uid", "mail", "cn", "entryUUID", [])


class TestRbacMembers(unittest.TestCase):
    def test_global_role_grants_membership(self):
        users = {
            "alice": {
                "username": "alice",
                "email": "alice@example.org",
                "firstname": "Alice",
                "lastname": "Liddell",
                "roles": ["administrator"],
            }
        }
        self.assertEqual(
            rbac_members(users, APP, "administrator"),
            [
                {
                    "username": "alice",
                    "email": "alice@example.org",
                    "name": "Alice Liddell",
                }
            ],
        )

    def test_user_without_the_role_is_not_a_member(self):
        users = {"bob": {"username": "bob", "roles": []}}
        self.assertEqual(rbac_members(users, APP, "administrator"), [])

    def test_username_attribute_wins_over_the_key(self):
        users = {"key": {"username": "zoe", "roles": ["administrator"]}}
        self.assertEqual(
            rbac_members(users, APP, "administrator"),
            [{"username": "zoe", "email": "", "name": "key"}],
        )

    def test_no_users_yield_no_members(self):
        self.assertEqual(rbac_members(None, APP, "administrator"), [])


class TestRbacUsers(unittest.TestCase):
    def test_every_user_is_listed_regardless_of_roles(self):
        users = {
            "zed": {"username": "zed", "email": "zed@example.org", "roles": []},
            "key": {"username": "amy", "firstname": "Amy", "lastname": "Pond"},
        }
        self.assertEqual(
            rbac_users(users),
            [
                {"username": "amy", "email": "", "name": "Amy Pond"},
                {"username": "zed", "email": "zed@example.org", "name": "zed"},
            ],
        )

    def test_no_users_yield_no_accounts(self):
        self.assertEqual(rbac_users(None), [])


class TestRbacLdapMembers(unittest.TestCase):
    def test_single_values_and_lists_are_flattened(self):
        entries = [
            {
                "dn": "uid=bob,ou=users",
                "uid": "bob",
                "mail": ["bob@example.org"],
                "cn": ["Bob Builder"],
                "entryUUID": ["b0b"],
            },
            {
                "dn": "uid=amy,ou=users",
                "uid": ["amy"],
                "mail": "amy@example.org",
                "cn": "Amy Pond",
                "entryUUID": "a3y",
            },
        ]
        self.assertEqual(
            rbac_ldap_members(entries, *ATTRIBUTES),
            [
                {
                    "username": "amy",
                    "email": "amy@example.org",
                    "name": "Amy Pond",
                    "uuid": "a3y",
                },
                {
                    "username": "bob",
                    "email": "bob@example.org",
                    "name": "Bob Builder",
                    "uuid": "b0b",
                },
            ],
        )

    def test_entry_without_login_is_dropped(self):
        self.assertEqual(rbac_ldap_members([{"dn": "cn=x"}], *ATTRIBUTES), [])

    def test_missing_mail_name_and_uuid_become_empty(self):
        self.assertEqual(
            rbac_ldap_members([{"uid": "amy"}], *ATTRIBUTES),
            [{"username": "amy", "email": "", "name": "", "uuid": ""}],
        )

    def test_no_entries_yield_no_members(self):
        self.assertEqual(rbac_ldap_members(None, *ATTRIBUTES), [])

    def test_declared_attributes_ride_along_and_missing_ones_become_empty(self):
        entries = [
            {"uid": "amy", "street": "TWFpbiBTdCAx", "jpegPhoto": ["/9g=", "AA=="]}
        ]

        members = rbac_ldap_members(
            entries, "uid", "mail", "cn", "entryUUID", ["street", "jpegPhoto", "l"]
        )

        self.assertEqual(
            members[0]["attributes"],
            {"street": "TWFpbiBTdCAx", "jpegPhoto": "/9g=", "l": ""},
        )

    def test_without_declared_attributes_members_keep_their_shape(self):
        self.assertNotIn(
            "attributes", rbac_ldap_members([{"uid": "amy"}], *ATTRIBUTES)[0]
        )


if __name__ == "__main__":
    unittest.main()
