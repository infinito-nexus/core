from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml

PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "ldap_container.sh"
ROLE = "svc-db-openldap"
APP = "web-app-wordpress"
USERS_DN = "ou=users,dc=example,dc=org"
ROLES_DN = "ou=roles,dc=example,dc=org"
ALICE = f"uid=alice,{USERS_DN}"
BOB = f"uid=bob,{USERS_DN}"
SVC = f"uid=svc,{USERS_DN}"


def _user(name: str, uid: int, **extra) -> dict:
    return {
        "username": name,
        "firstname": name,
        "lastname": "Example",
        "uid": uid,
        "gid": uid,
        "email": f"{name}@example.org",
        "roles": ["administrator"],
        "accounts": ["directory", "identity"],
        "password": f"{name}-secret",
        "password_update": False,
        **extra,
    }


EXTRA = {
    "OPENLDAP_PRIMARY_CID": "writer",
    "OPENLDAP_PRIMARY_NODE": "localhost",
    "OPENLDAP_PROVISION_USERS": True,
    "OPENLDAP_PROVISION_GROUPS": True,
    "OPENLDAP_PROVISION_UPDATE": True,
    "OPENLDAP_USER_AUXILIARY_CLASSES": ["infinitoUser"],
    "OPENLDAP_USERS": {
        "alice": _user("alice", 2001),
        "bob": _user("bob", 2002),
        "svc": _user("svc", 2003, accounts=["directory"], roles=[]),
    },
    "LDAP": {
        "DN": {
            "ROOT": "dc=example,dc=org",
            "OU": {
                "USERS": USERS_DN,
                "ROLES": ROLES_DN,
                "GROUPS": "ou=groups,dc=example,dc=org",
            },
        },
        "USER": {
            "OBJECTS": {"STRUCTURAL": ["person", "inetOrgPerson", "posixAccount"]},
            "ATTRIBUTES": {"ID": "uid", "FULLNAME": "cn"},
        },
        "RBAC": {
            "FLAVORS": ["groupOfNames"],
            "EMPTY_MEMBER_DN": "cn=__placeholder__,dc=example,dc=org",
        },
    },
    "MASK_CREDENTIALS_IN_LOGS": False,
    "ansible_become": False,
    "ansible_python_interpreter": sys.executable,
}


def _provision(root: Path, *, users: list[str], mail_holders: list[str]) -> dict:
    """Run the entry tasks against a directory that only answers searches.

    Args:
        root: an empty directory for the stand-in and what it received.
        users: DNs the directory holds before the run.
        mail_holders: DNs among them that hold a mail address.

    Returns:
        ``rc``, the combined ``output``, the ``modified`` LDIF records and
        the ``passwords`` calls.
    """
    (root / "bin").mkdir()
    shutil.copy(FIXTURE, root / "bin" / "container")
    (root / "bin" / "container").chmod(0o755)
    for name, dns in (("users", users), ("mail_holders", mail_holders)):
        (root / name).write_text(
            "".join(f"dn: {dn}\n\n" for dn in dns), encoding="utf-8"
        )
    dump_yaml(
        root / "inventory.yml",
        {
            "all": {
                "children": {
                    group: {"hosts": {"localhost": {"ansible_connection": "local"}}}
                    for group in (ROLE, APP)
                }
            }
        },
    )
    dump_yaml(
        root / "play.yml",
        [
            {
                "hosts": "localhost",
                "gather_facts": False,
                "tasks": [
                    {
                        "ansible.builtin.include_role": {
                            "name": ROLE,
                            "tasks_from": "ha/04_entries.yml",
                        }
                    }
                ],
            }
        ],
    )
    result = subprocess.run(
        [
            str(PLAYBOOK),
            "-i",
            str(root / "inventory.yml"),
            str(root / "play.yml"),
            "-e",
            json.dumps(EXTRA),
        ],
        cwd=str(PROJECT_ROOT),
        env={
            **os.environ,
            "PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "STUB_ROOT": str(root),
            "ANSIBLE_CONFIG": str(Path(PROJECT_ROOT) / "ansible.cfg"),
            "ANSIBLE_HOME": str(root / "ansible-home"),
            "ANSIBLE_LOCAL_TEMP": str(root / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(root / "ansible-remote"),
            "ANSIBLE_NOCOLOR": "1",
        },
        capture_output=True,
        text=True,
        check=False,
    )

    def received(name: str) -> str:
        return read_text(str(root / name)) if (root / name).is_file() else ""

    return {
        "rc": result.returncode,
        "output": result.stdout + result.stderr,
        "modified": [
            record.strip().splitlines()
            for record in received("modified.ldif").split("\n\n")
            if record.strip()
        ],
        "passwords": received("passwords").splitlines(),
    }


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestHaEntries(unittest.TestCase):
    run_: ClassVar[dict] = {}

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cls.run_ = _provision(Path(tmp), users=[ALICE, SVC], mail_holders=[ALICE])

    def setUp(self) -> None:
        self.assertEqual(0, self.run_["rc"], self.run_["output"])

    def _records(self, attribute: str) -> list[list[str]]:
        return [
            record
            for record in self.run_["modified"]
            if any(line.startswith(f"{attribute}: ") for line in record)
        ]

    def test_only_the_new_user_joins_the_groups_that_existed(self) -> None:
        members = self._records("member")
        self.assertIn(
            [
                f"dn: cn={APP}-administrator,{ROLES_DN}",
                "changetype: modify",
                "add: member",
                f"member: {BOB}",
            ],
            members,
        )
        self.assertEqual({f"member: {BOB}"}, {record[-1] for record in members})

    def test_a_mail_address_the_directory_holds_is_never_replaced(self) -> None:
        self.assertEqual(
            {f"dn: {BOB}": "add: mail", f"dn: {SVC}": "add: mail"},
            {record[0]: record[2] for record in self._records("mail")},
        )

    def test_only_the_new_identity_gets_its_initial_password(self) -> None:
        self.assertEqual(1, len(self.run_["passwords"]), self.run_["passwords"])
        self.assertTrue(self.run_["passwords"][0].endswith(BOB))


if __name__ == "__main__":
    unittest.main()
