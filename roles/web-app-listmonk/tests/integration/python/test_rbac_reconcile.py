from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-listmonk"
RECONCILE = ROLE / "files/sql/rbac_reconcile.sql"
ACCOUNTS = ROLE / "tests/integration/python/fixtures/accounts.sql"
PG_CTL = shutil.which(
    "pg_ctl",
    path=os.pathsep.join(
        [
            os.environ["PATH"],
            *map(str, sorted(Path("/usr/lib/postgresql").glob("*/bin"))),
        ]
    ),
)
SERVER_ACCOUNT = (
    {"user": "postgres", "group": "postgres", "extra_groups": []}
    if os.geteuid() == 0
    else {}
)
ADMINISTRATOR = {"username": "administrator", "email": "administrator@example.invalid"}


def member(username: str, email: str) -> dict[str, str]:
    """
    Args:
        username: login name in the directory.
        email: address in the directory.

    Returns:
        The member as the hook receives it.
    """
    return {"username": username, "email": email, "name": username}


@unittest.skipUnless(PG_CTL, "PostgreSQL server is required")
class TestRbacReconcile(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        workdir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(workdir.cleanup)
        cls.socket = workdir.name
        if SERVER_ACCOUNT:
            shutil.chown(workdir.name, SERVER_ACCOUNT["user"])
        data = f"{workdir.name}/data"
        cls._server("initdb", "-D", data, "-o", "-A trust -U postgres --no-sync")
        cls.addClassCleanup(cls._server, "stop", "-D", data, "-m", "immediate")
        cls._server(
            "start",
            "-w",
            "-D",
            data,
            "-l",
            f"{workdir.name}/log",
            "-o",
            f"-c listen_addresses='' -k {workdir.name}",
        )

    @classmethod
    def _server(cls, *args: str) -> None:
        subprocess.run(
            [PG_CTL, *args],
            check=True,
            stdout=subprocess.DEVNULL,
            cwd=cls.socket,
            **SERVER_ACCOUNT,
        )

    def setUp(self) -> None:
        self.query("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        self.query(read_text(str(ACCOUNTS)))

    def _psql(self, sql: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                Path(PG_CTL).with_name("psql"),
                "-h",
                self.socket,
                "-U",
                "postgres",
                "-v",
                "ON_ERROR_STOP=1",
                "-qtA",
            ],
            input=sql,
            env={**os.environ, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def query(self, sql: str) -> str:
        """
        Args:
            sql: statements to run in the Listmonk database.

        Returns:
            What psql prints.
        """
        result = self._psql(sql, {})
        self.assertEqual(0, result.returncode, result.stderr)
        return result.stdout

    def reconcile(self, **members: list[dict[str, str]]) -> list[str]:
        """Run the hook's SQL with the variables tasks/04_rbac.yml passes.

        Args:
            members: the members of each role group.

        Returns:
            The lines the hook prints.
        """
        role_vars = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
        result = self._psql(
            read_text(str(RECONCILE)),
            {
                "RBAC_MEMBERS": json.dumps(members),
                "LISTMONK_RBAC_ROLES": json.dumps(role_vars["LISTMONK_RBAC_ROLES"]),
                "LISTMONK_RBAC_ADMINISTRATOR": json.dumps(ADMINISTRATOR),
                "LISTMONK_RBAC_PROTECTED": json.dumps([ADMINISTRATOR["username"]]),
                "LISTMONK_RBAC_ADMIN_ROLE": role_vars["LISTMONK_RBAC_ADMIN_ROLE"],
                "LISTMONK_RBAC_ADMIN_ROLE_ID": str(
                    role_vars["LISTMONK_SUPER_ADMIN_ROLE_ID"]
                ),
            },
        )
        self.assertEqual(0, result.returncode, result.stderr)
        return result.stdout.splitlines()

    def accounts(self) -> dict[str, list[str]]:
        """
        Returns:
            Address, role and status of every account, by user name.
        """
        return json.loads(
            self.query(
                "SELECT json_object_agg(u.username, json_build_array(u.email, r.name, u.status))"
                " FROM users u JOIN roles r ON r.id = u.user_role_id"
            )
        )

    def test_a_changed_address_reaches_the_account_of_the_member(self) -> None:
        self.reconcile(viewer=[member("alice", "old@example.invalid")])

        output = self.reconcile(viewer=[member("alice", "New@example.invalid")])

        self.assertEqual(["CHANGED alice email"], output)
        self.assertEqual(
            ["new@example.invalid", "viewer", "enabled"], self.accounts()["alice"]
        )
        self.assertEqual(
            ["UNCHANGED"],
            self.reconcile(viewer=[member("alice", "New@example.invalid")]),
        )

    def test_a_member_locked_out_by_a_changed_address_gets_back_in(self) -> None:
        self.reconcile(viewer=[member("alice", "old@example.invalid")])
        self.reconcile(viewer=[])
        self.assertEqual("disabled", self.accounts()["alice"][2])

        self.reconcile(manager=[member("alice", "new@example.invalid")])

        self.assertEqual(
            ["new@example.invalid", "manager", "enabled"], self.accounts()["alice"]
        )

    def test_an_account_the_hook_did_not_create_keeps_its_address(self) -> None:
        for foreign in (
            "UPDATE users SET password = 'hash' WHERE username = 'alice'",
            "UPDATE users SET type = 'api' WHERE username = 'alice'",
        ):
            with self.subTest(foreign=foreign):
                self.setUp()
                self.reconcile(viewer=[member("alice", "old@example.invalid")])
                self.query(foreign)

                with self.assertRaisesRegex(AssertionError, "is not converged"):
                    self.reconcile(viewer=[member("alice", "new@example.invalid")])

                self.assertEqual("old@example.invalid", self.accounts()["alice"][0])

    def test_the_administrator_keeps_the_address_of_the_inventory(self) -> None:
        self.query("UPDATE users SET password = NULL WHERE username = 'administrator'")

        with self.assertRaisesRegex(AssertionError, "is not converged"):
            self.reconcile(
                administrator=[member("administrator", "directory@example.invalid")]
            )

        self.assertEqual(ADMINISTRATOR["email"], self.accounts()["administrator"][0])

    def test_an_address_another_account_holds_stays_with_that_account(self) -> None:
        self.reconcile(
            viewer=[
                member("alice", "alice@example.invalid"),
                member("bob", "bob@example.invalid"),
            ]
        )
        self.query(
            "UPDATE users SET email = 'Bob@example.invalid' WHERE username = 'bob'"
        )

        self.reconcile(viewer=[member("alice", "bob@example.invalid")])

        self.assertEqual("alice@example.invalid", self.accounts()["alice"][0])
        self.assertEqual("Bob@example.invalid", self.accounts()["bob"][0])

    def test_a_name_in_other_letters_does_not_stop_the_removal_of_rights(self) -> None:
        self.reconcile(
            viewer=[
                member("alice", "old@example.invalid"),
                member("bob", "bob@example.invalid"),
            ]
        )
        self.query(
            "INSERT INTO users (username, password_login, email, name, type, user_role_id, status)"
            " VALUES ('Alice', false, 'other@example.invalid', 'Alice', 'user', 1, 'enabled')"
        )

        self.reconcile(viewer=[member("alice", "new@example.invalid")])

        accounts = self.accounts()
        self.assertEqual("new@example.invalid", accounts["alice"][0])
        self.assertEqual(["other@example.invalid", "disabled"], accounts["Alice"][::2])
        self.assertEqual("disabled", accounts["bob"][2])

    def rights(self) -> dict[str, dict[str, object]]:
        """
        Returns:
            For every account, by user name: its status, whether it holds role 1
            (which may do everything), the permissions of its role, its list role
            and the number of its sessions.
        """
        return json.loads(
            self.query(
                "SELECT json_object_agg(u.username, json_build_object("
                "'status', u.status, 'super_admin', r.id = 1,"
                " 'permissions', r.permissions, 'list_role', u.list_role_id, 'sessions',"
                " (SELECT count(*) FROM sessions s WHERE s.data->>'user_id' = u.id::text)))"
                " FROM users u JOIN roles r ON r.id = u.user_role_id"
            )
        )

    def sign_everybody_in(self) -> None:
        self.query(
            "INSERT INTO sessions (id, data)"
            " SELECT gen_random_uuid(), json_build_object('user_id', id, 'oidc_token', 'token')"
            " FROM users"
        )

    def test_a_member_who_leaves_keeps_no_right_and_no_session(self) -> None:
        alice, bob = (
            member(name, f"{name}@example.invalid") for name in ("alice", "bob")
        )
        self.reconcile(administrator=[alice], viewer=[bob])
        self.query("UPDATE users SET list_role_id = 2 WHERE username = 'alice'")
        self.sign_everybody_in()

        output = self.reconcile(viewer=[bob])

        self.assertEqual(["CHANGED alice disabled", "CHANGED alice signed out"], output)
        rights = self.rights()
        self.assertEqual(
            {
                "status": "disabled",
                "super_admin": False,
                "permissions": [],
                "list_role": None,
                "sessions": 0,
            },
            rights["alice"],
        )
        self.assertEqual(1, rights["bob"]["sessions"])
        self.assertEqual(1, rights["administrator"]["sessions"])
        self.assertTrue(rights["administrator"]["super_admin"])
        self.assertEqual(["UNCHANGED"], self.reconcile(viewer=[bob]))

        self.reconcile(manager=[alice], viewer=[bob])
        self.assertEqual("manager", self.accounts()["alice"][1])

    def test_an_account_disabled_by_an_earlier_version_loses_its_role(self) -> None:
        self.reconcile(administrator=[member("alice", "alice@example.invalid")])
        self.query("UPDATE users SET status = 'disabled' WHERE username = 'alice'")
        self.sign_everybody_in()

        self.reconcile()

        rights = self.rights()["alice"]
        self.assertFalse(rights["super_admin"])
        self.assertEqual([], rights["permissions"])
        self.assertEqual(0, rights["sessions"])

    def test_the_role_without_access_gets_its_permissions_taken_back(self) -> None:
        self.reconcile(viewer=[member("alice", "alice@example.invalid")])
        self.reconcile()
        self.query(
            "UPDATE roles SET permissions = '{users:manage}'"
            " WHERE id = (SELECT user_role_id FROM users WHERE username = 'alice')"
        )

        self.reconcile()

        self.assertEqual([], self.rights()["alice"]["permissions"])


if __name__ == "__main__":
    unittest.main()
