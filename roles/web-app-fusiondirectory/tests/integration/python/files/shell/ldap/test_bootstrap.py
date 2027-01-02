import base64
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

BOOTSTRAP = PROJECT_ROOT / "roles/web-app-fusiondirectory/files/shell/ldap/bootstrap.sh"
BASE = "dc=example,dc=test"
ACLROLES = f"ou=aclroles,{BASE}"
ADMIN_ROLE = f"cn=admin,{ACLROLES}"
USER_MANAGER_ROLE = f"cn=user-manager,{ACLROLES}"
USER_LIST_ROLE = f"cn=user-list,{ACLROLES}"
SELF_SERVICE_ROLE = f"cn=self-service,{ACLROLES}"
OLD_ADMIN = f"uid=platform_administrator,ou=users,{BASE}"
NEW_ADMIN = f"uid=platformadmin,ou=users,{BASE}"
BIBER = f"uid=biber,ou=users,{BASE}"
ADMIN_MEMBER = f"uid=adminmember,ou=users,{BASE}"
EDITOR_MEMBER = f"uid=editormember,ou=users,{BASE}"
REALM_MANAGER = f"uid=realmmanager,ou=users,{BASE}"
GONE = f"uid=gone,ou=users,{BASE}"
ADMIN_GROUP = f"cn=web-app-fusiondirectory-administrator,ou=roles,{BASE}"
PRIVILEGED_GROUPS = [
    f"cn=web-app-keycloak-user-manager,ou=roles,{BASE}",
    f"cn=web-app-lam-administrator,ou=roles,{BASE}",
    f"cn=web-app-phpldapadmin-administrator,ou=roles,{BASE}",
]
USER_MANAGER_GROUP = f"cn=web-app-fusiondirectory-user-manager,ou=roles,{BASE}"
SELF_SERVICE_GROUP = f"cn=web-app-fusiondirectory-self-service,ou=roles,{BASE}"
CONFIG = f"cn=config,ou=fusiondirectory,{BASE}"
EXISTING = [
    ACLROLES,
    ADMIN_ROLE,
    USER_MANAGER_ROLE,
    SELF_SERVICE_ROLE,
    f"ou=fusiondirectory,{BASE}",
    CONFIG,
    f"ou=locks,ou=fusiondirectory,{BASE}",
    f"ou=snapshots,{BASE}",
    NEW_ADMIN,
    BIBER,
    ADMIN_GROUP,
    USER_MANAGER_GROUP,
    SELF_SERVICE_GROUP,
]

STUB = """#!/usr/bin/env python3
import os
import sys

tool = os.path.basename(sys.argv[0])
args = sys.argv[1:]
acl_file = os.environ["STUB_ACL_FILE"]
with open(acl_file, encoding="utf-8") as held:
    acl = held.read().splitlines()
if tool != "ldapsearch":
    ldif = sys.stdin.read()
    with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as log:
        log.write(f"--- {tool}\\n{ldif}")
    operation = None
    for line in ldif.splitlines():
        if line in ("delete: gosaAclEntry", "add: gosaAclEntry"):
            operation = line.split(":")[0]
        elif line == "-":
            operation = None
        elif operation and line.startswith("gosaAclEntry: "):
            value = line.removeprefix("gosaAclEntry: ")
            if operation == "delete":
                acl.remove(value)
            else:
                acl.append(value)
    with open(acl_file, "w", encoding="utf-8") as held:
        held.write("\\n".join(acl))
    sys.exit(0)
base = args[args.index("-b") + 1]
if base in os.environ["STUB_FAIL"].splitlines():
    sys.exit(1)
if base == "cn=schema,cn=config":
    for index, name in enumerate(("core-fd", "core-fd-conf", "ldapns", "template-fd")):
        print(f"dn: cn={{{index}}}{name},cn=schema,cn=config")
    sys.exit(0)
if "gosaAclEntry" in args:
    print(f"dn: {base}\\nobjectClass: gosaAcl")
    for value in acl:
        print(f"gosaAclEntry: {value}")
    sys.exit(0)
if base not in os.environ["STUB_EXISTING"].splitlines():
    sys.exit(32)
print(f"dn: {base}")
print(f"fdLoginMethod: {os.environ['FD_LOGIN_METHOD']}")
print(f"fdHttpHeaderAuthHeaderName: {os.environ['FD_HTTP_HEADER_NAME']}")
"""


def _b64(value):
    return base64.b64encode(value.encode()).decode()


def _unb64(value):
    return base64.b64decode(value).decode()


def _acl(priority, role, *members):
    return f"{priority}:subtree:{_b64(role)}:{','.join(_b64(m) for m in members)}"


USERS = f"ou=users,{BASE}"
DIRECTORY = [
    {"dn": BASE, "objectClass": ["dcObject", "organization"]},
    {"dn": USERS, "objectClass": ["organizationalUnit"], "ou": ["users"]},
    {
        "dn": f"ou=groups,{BASE}",
        "objectClass": ["organizationalUnit"],
        "ou": ["groups"],
    },
    {"dn": NEW_ADMIN, "objectClass": ["inetOrgPerson"], "uid": ["platformadmin"]},
    {"dn": BIBER, "objectClass": ["inetOrgPerson"], "uid": ["biber"]},
    {
        "dn": ADMIN_MEMBER,
        "objectClass": ["inetOrgPerson"],
        "uid": ["adminmember"],
        "memberof": [ADMIN_GROUP],
    },
    {
        "dn": EDITOR_MEMBER,
        "objectClass": ["inetOrgPerson"],
        "uid": ["editormember"],
        "memberof": [PRIVILEGED_GROUPS[2]],
    },
    {
        "dn": REALM_MANAGER,
        "objectClass": ["inetOrgPerson"],
        "uid": ["realmmanager"],
        "memberof": [PRIVILEGED_GROUPS[0]],
    },
]


def _decode_entry(entry):
    fields = entry.split(":")
    return {
        "priority": int(fields[0]),
        "type": fields[1],
        "role": _unb64(fields[2]),
        "members": [_unb64(member) for member in fields[3].split(",")],
        "targetfilter": _unb64(fields[5]) if len(fields) > 5 else None,
    }


def _parse_filter(text, pos):
    """Args:
        text: filter string.
        pos: index of the opening parenthesis.
    Returns:
        (node, index after the closing parenthesis); a node is (op, [nodes])
        for & | !, or ("=", attribute, value).
    """
    assert text[pos] == "(", text
    if text[pos + 1] in "&|!":
        op, pos, children = text[pos + 1], pos + 2, []
        while text[pos] == "(":
            child, pos = _parse_filter(text, pos)
            children.append(child)
        assert text[pos] == ")", text
        return (op, children), pos + 1
    end = text.index(")", pos)
    attribute, value = text[pos + 1 : end].split("=", 1)
    unescaped = re.sub(r"\\([0-9a-fA-F]{2})", lambda m: chr(int(m[1], 16)), value)
    return ("=", attribute.lower(), unescaped), end + 1


def _matches(node, entry):
    if node[0] == "&":
        return all(_matches(child, entry) for child in node[1])
    if node[0] == "|":
        return any(_matches(child, entry) for child in node[1])
    if node[0] == "!":
        return not _matches(node[1][0], entry)
    _, attribute, value = node
    held = (
        [entry["dn"]]
        if attribute == "entrydn"
        else entry.get(attribute if attribute != "objectclass" else "objectClass", [])
    )
    if value == "*":
        return bool(held)
    return value.lower() in [item.lower() for item in held]


def _targets(entry):
    if entry["targetfilter"] is None:
        return [BASE]
    node, _ = _parse_filter(entry["targetfilter"], 0)
    return [e["dn"] for e in DIRECTORY if _matches(node, e)]


def _covers(acl, role, member, dn):
    """Args:
        acl: raw gosaAclEntry values.
        role: role DN.
        member: member DN.
        dn: entry the right is asked for.
    Returns:
        True when a subtree rule on dn or an ancestor, or a base rule on dn,
        applies; a target filter narrows a rule to the entries it matches.
    """
    for value in acl:
        entry = _decode_entry(value)
        if entry["role"] != role or member not in entry["members"]:
            continue
        subtree = entry["type"] == "subtree"
        if any(
            dn == target or (subtree and dn.endswith(f",{target}"))
            for target in _targets(entry)
        ):
            return True
    return False


class TestBootstrap(unittest.TestCase):
    def _converged(self):
        result, _ = self._run([], [])
        self.assertEqual(0, result.returncode, result.stderr)
        return list(self.acl)

    def _run(self, acl, fail):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            for tool in ("ldapsearch", "ldapmodify", "ldapadd"):
                stub = bin_dir / tool
                stub.write_text(STUB, encoding="utf-8")
                stub.chmod(0o755)
            log = root / "modify.log"
            log.write_text("", encoding="utf-8")
            held = root / "acl"
            held.write_text("\n".join(acl), encoding="utf-8")
            env = {
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(log),
                "STUB_ACL_FILE": str(held),
                "STUB_EXISTING": "\n".join(EXISTING),
                "STUB_FAIL": "\n".join(fail),
                "LDAP01_HOST": "ldap",
                "LDAP01_PORT": "389",
                "LDAP01_BASE_DN": BASE,
                "LDAP01_ADMIN_DN": f"cn=administrator,{BASE}",
                "LDAP01_ADMIN_PASS": "bind-value-0",
                "FD_ADMIN_DN": NEW_ADMIN,
                "FD_ADMINISTRATOR_GROUP_DN": ADMIN_GROUP,
                "FD_PRIVILEGED_GROUP_DNS": ";".join(PRIVILEGED_GROUPS),
                "FD_USER_MANAGER_GROUP_DN": USER_MANAGER_GROUP,
                "FD_SELF_SERVICE_GROUP_DN": SELF_SERVICE_GROUP,
                "FD_GROUP_RDN": "ou=groups",
                "FD_HTTP_HEADER_NAME": "X_FORWARDED_PREFERRED_USERNAME",
                "FD_LOGIN_ATTRIBUTE": "uid",
                "FD_LOGIN_METHOD": "LoginHTTPHeader",
                "FD_OGROUP_RDN": "ou=groups",
                "FD_THEME": "breezy",
                "FD_TIMEZONE": "Europe/Berlin",
                "FD_USER_RDN": "ou=users",
            }
            result = subprocess.run(
                ["bash", str(BOOTSTRAP)],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.acl = held.read_text(
                encoding="utf-8"
            ).splitlines()  # nocheck: cache-read tempdir
            return result, log.read_text(
                encoding="utf-8"
            )  # nocheck: cache-read tempdir

    def test_an_acl_entry_whose_only_member_is_gone_is_deleted(self):
        clean = self._converged()
        stale = _acl(20, ADMIN_ROLE, OLD_ADMIN)
        result, log = self._run([stale, *clean], [])
        self.assertEqual(sorted(clean), sorted(self.acl))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn(f"delete: gosaAclEntry\ngosaAclEntry: {stale}\n", log)
        self.assertNotIn(f"gosaAclEntry: {stale}\n-\nadd:", log)
        self.assertIn(f"revoked ACL entry 20 from {OLD_ADMIN}", result.stdout)

    def test_an_acl_entry_keeps_its_members_that_still_exist(self):
        clean = self._converged()
        mixed = _acl(20, USER_MANAGER_ROLE, GONE, BIBER)
        result, log = self._run([*clean, mixed], [])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn(
            f"delete: gosaAclEntry\ngosaAclEntry: {mixed}\n-\n"
            f"add: gosaAclEntry\ngosaAclEntry: {_acl(20, USER_MANAGER_ROLE, BIBER)}\n",
            log,
        )

    def test_entries_whose_members_all_exist_stay_untouched(self):
        clean = self._converged()
        result, log = self._run(clean, [])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(clean, self.acl)
        self.assertNotIn("delete:", log)
        self.assertNotIn("revoked", result.stdout)
        self.assertNotIn("granted", result.stdout)

    def test_a_grant_after_a_revoke_takes_the_priority_after_the_highest_left(self):
        clean = self._converged()
        others = [
            value for value in clean if NEW_ADMIN not in _decode_entry(value)["members"]
        ]
        result, _ = self._run([_acl(7, ADMIN_ROLE, OLD_ADMIN), *others], [])
        self.assertEqual(0, result.returncode, result.stderr)
        priorities = [_decode_entry(value)["priority"] for value in self.acl]
        self.assertEqual(len(priorities), len(set(priorities)))
        regranted = [
            _decode_entry(value)
            for value in self.acl
            if NEW_ADMIN in _decode_entry(value)["members"]
        ]
        self.assertEqual(
            [max(_decode_entry(value)["priority"] for value in others) + 1],
            [entry["priority"] for entry in regranted],
        )

    def test_a_member_lookup_that_errors_fails_instead_of_revoking(self):
        clean = self._converged()
        stale = _acl(20, ADMIN_ROLE, OLD_ADMIN)
        result, log = self._run([stale, *clean], [OLD_ADMIN])
        self.assertNotEqual(0, result.returncode)
        self.assertNotIn("delete:", log)

    def test_user_manager_manages_ordinary_users_but_not_the_platform_admin(self):
        self._converged()
        self.assertTrue(_covers(self.acl, USER_MANAGER_ROLE, USER_MANAGER_GROUP, BIBER))
        self.assertFalse(
            _covers(self.acl, USER_MANAGER_ROLE, USER_MANAGER_GROUP, NEW_ADMIN)
        )
        self.assertFalse(
            _covers(self.acl, USER_MANAGER_ROLE, USER_MANAGER_GROUP, ADMIN_MEMBER)
        )
        self.assertFalse(
            _covers(self.acl, USER_MANAGER_ROLE, USER_MANAGER_GROUP, EDITOR_MEMBER)
        )
        self.assertFalse(
            _covers(self.acl, USER_MANAGER_ROLE, USER_MANAGER_GROUP, REALM_MANAGER)
        )
        self.assertTrue(_covers(self.acl, ADMIN_ROLE, ADMIN_GROUP, NEW_ADMIN))
        self.assertTrue(_covers(self.acl, ADMIN_ROLE, NEW_ADMIN, NEW_ADMIN))

    def test_user_manager_opens_the_user_list_and_gains_no_right_on_an_entry(self):
        self._converged()
        self.assertTrue(_covers(self.acl, USER_LIST_ROLE, USER_MANAGER_GROUP, BASE))
        for person in (USERS, BIBER, NEW_ADMIN, ADMIN_MEMBER):
            with self.subTest(person=person):
                self.assertFalse(
                    _covers(self.acl, USER_LIST_ROLE, USER_MANAGER_GROUP, person)
                )

    def test_an_unfiltered_user_manager_grant_is_replaced_not_kept(self):
        legacy = _acl(8, USER_MANAGER_ROLE, USER_MANAGER_GROUP)
        result, _ = self._run([legacy], [])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotIn(legacy, self.acl)
        self.assertFalse(
            _covers(self.acl, USER_MANAGER_ROLE, USER_MANAGER_GROUP, NEW_ADMIN)
        )
        self.assertTrue(_covers(self.acl, USER_MANAGER_ROLE, USER_MANAGER_GROUP, BIBER))


if __name__ == "__main__":
    unittest.main()
