# covers: roles/web-app-homeassistant/** tests/unit/*/roles/web-app-homeassistant/** utils/** group_vars/** plugins/** library/** templates/** roles/svc-db-openldap/files/python/ldap/client.py
import contextlib
import io
import sys
import types
import unittest

from utils.cache.files import read_text

from . import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT
    / "roles"
    / "web-app-homeassistant"
    / "files"
    / "python"
    / "ldap_login.py"
)
LDAP_CLIENT = (
    PROJECT_ROOT
    / "roles"
    / "svc-db-openldap"
    / "files"
    / "python"
    / "ldap"
    / "client.py"
)
USERS_DN = "ou=users,dc=example,dc=org"
ADMIN_GROUP = "cn=web-app-homeassistant-administrator,ou=roles,dc=example,dc=org"
USER_GROUP = "cn=web-app-homeassistant-user,ou=roles,dc=example,dc=org"
BIBER_DN = "uid=biber,ou=users,dc=example,dc=org"
ARGUMENTS = [
    "--uri",
    "ldap://openldap:389",
    "--users-dn",
    USERS_DN,
    "--login-attribute",
    "uid",
    "--display-attribute",
    "displayName",
    "--name-part-attribute",
    "givenName",
    "--name-part-attribute",
    "sn",
    "--admin-group",
    ADMIN_GROUP,
    "--user-group",
    USER_GROUP,
]


def load_module():
    if "ldap_client" not in sys.modules:
        sys.modules["ldap_client"] = types.ModuleType("ldap_client")
        exec(
            compile(read_text(str(LDAP_CLIENT)), str(LDAP_CLIENT), "exec"),
            sys.modules["ldap_client"].__dict__,
        )
    module = types.ModuleType("homeassistant_ldap_login")
    exec(compile(read_text(str(SCRIPT)), str(SCRIPT), "exec"), module.__dict__)
    return module


class StubDirectory:
    """
    Args:
        mod: the loaded sign-in script.
        entries: ``(dn, {lowercased attribute: [values]})`` pairs.
        password: the password of every entry.
    """

    def __init__(self, mod, entries, password):
        self.mod = mod
        self.entries = entries
        self.password = password
        self.signed_in = False
        self.binds = []
        self.closed = False

    def named(self, dn):
        wanted = self.mod.normalize_dn(dn)
        return [
            entry for entry in self.entries if self.mod.normalize_dn(entry[0]) == wanted
        ]

    def bind(self, dn, password):
        self.binds.append(dn)
        self.signed_in = bool(self.named(dn)) and password == self.password
        return self.mod.SUCCESS if self.signed_in else 49

    def search(self, base, scope, search_filter, attributes):
        if not self.signed_in:
            raise self.mod.DirectoryError("search answered result code 50")
        return self.named(base)

    def close(self):
        self.closed = True


def entry(member_of, **attributes):
    values = {"uid": ["biber"], "memberof": member_of}
    values.update({key.lower(): value for key, value in attributes.items()})
    return [(BIBER_DN, values)]


class LdapLoginDecisionTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()
        self.options = self.mod.parse_arguments(ARGUMENTS)

    def test_administrator_group_wins_over_user_group(self):
        self.assertEqual(
            self.mod.group_for([USER_GROUP, ADMIN_GROUP], ADMIN_GROUP, USER_GROUP),
            "system-admin",
        )

    def test_user_group_maps_to_system_users(self):
        self.assertEqual(
            self.mod.group_for([USER_GROUP], ADMIN_GROUP, USER_GROUP), "system-users"
        )

    def test_group_match_ignores_case_and_spacing(self):
        spaced = USER_GROUP.upper().replace(",", ", ")
        self.assertEqual(
            self.mod.group_for([spaced], ADMIN_GROUP, USER_GROUP), "system-users"
        )

    def test_no_role_group_is_refused(self):
        other = "cn=web-app-nextcloud-administrator,ou=roles,dc=example,dc=org"
        self.assertIsNone(self.mod.group_for([other], ADMIN_GROUP, USER_GROUP))

    def test_member_signs_in_with_display_name(self):
        directory = StubDirectory(
            self.mod, entry([ADMIN_GROUP], displayName=["Biber  Beaver"]), "secret"
        )

        self.assertEqual(
            self.mod.authenticate(directory, self.options, "biber", "secret"),
            ("Biber Beaver", "system-admin"),
        )

    def test_name_falls_back_to_name_parts(self):
        directory = StubDirectory(
            self.mod, entry([USER_GROUP], givenName=["Biber"], sn=["Beaver"]), "secret"
        )

        self.assertEqual(
            self.mod.authenticate(directory, self.options, "biber", "secret"),
            ("Biber Beaver", "system-users"),
        )

    def test_wrong_password_is_refused(self):
        directory = StubDirectory(self.mod, entry([ADMIN_GROUP]), "secret")

        self.assertIsNone(
            self.mod.authenticate(directory, self.options, "biber", "wrong")
        )

    def test_member_of_no_role_group_is_refused(self):
        directory = StubDirectory(self.mod, entry([]), "secret")

        self.assertIsNone(
            self.mod.authenticate(directory, self.options, "biber", "secret")
        )

    def test_differently_cased_login_is_refused(self):
        directory = StubDirectory(self.mod, entry([ADMIN_GROUP]), "secret")

        self.assertIsNone(
            self.mod.authenticate(directory, self.options, "Biber", "secret")
        )

    def test_empty_password_never_reaches_the_directory(self):
        directory = StubDirectory(self.mod, entry([ADMIN_GROUP]), "")

        self.assertIsNone(self.mod.authenticate(directory, self.options, "biber", ""))
        self.assertEqual(directory.binds, [])

    def test_a_login_name_cannot_name_another_entry(self):
        directory = StubDirectory(self.mod, entry([ADMIN_GROUP]), "secret")

        self.assertIsNone(
            self.mod.authenticate(
                directory, self.options, "x+uid=biber,ou=users", "secret"
            )
        )
        self.assertEqual(
            directory.binds, [f"uid=x\\2buid\\3dbiber\\2cou\\3dusers,{USERS_DN}"]
        )

    def test_a_name_with_umlaut_and_space_is_escaped_by_its_octets(self):
        self.assertEqual(
            self.mod.account_dn("uid", "jörg b", USERS_DN),
            f"uid=j\\c3\\b6rg\\20b,{USERS_DN}",
        )


class LdapLoginMainTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()

    def run_main(self, environ):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = self.mod.main(ARGUMENTS, environ)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_member_prints_name_and_group(self):
        directory = StubDirectory(
            self.mod, entry([USER_GROUP], displayName=["Biber"]), "secret"
        )
        self.mod.Connection = lambda uri: directory

        code, stdout, _ = self.run_main({"username": "biber", "password": "secret"})

        self.assertEqual(code, 0)
        self.assertEqual(stdout.splitlines(), ["name = Biber", "group = system-users"])
        self.assertTrue(directory.closed)

    def test_refusal_exits_one_without_output(self):
        directory = StubDirectory(self.mod, entry([]), "secret")
        self.mod.Connection = lambda uri: directory

        code, stdout, _ = self.run_main({"username": "biber", "password": "secret"})

        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")

    def test_unreachable_directory_exits_one_without_the_password(self):
        def unreachable(uri):
            raise OSError("connection refused")

        self.mod.Connection = unreachable

        code, stdout, stderr = self.run_main(
            {"username": "biber", "password": "very-secret"}
        )

        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertNotIn("very-secret", stderr)


if __name__ == "__main__":
    unittest.main()
