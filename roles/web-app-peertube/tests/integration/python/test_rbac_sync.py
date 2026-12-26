from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

ROLE = PROJECT_ROOT / "roles/web-app-peertube"
SCRIPT = ROLE / "files/python/rbac/sync.py"
SQL_DIR = ROLE / "files/sql/rbac"
ACCOUNTS = ROLE / "tests/integration/python/fixtures/accounts.sql"
PLUGIN = "peertube-plugin-auth-openid-connect"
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

_spec = importlib.util.spec_from_file_location("peertube_rbac_sync", SCRIPT)
sync = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync)


def in_database_container(
    argv: list[str], *, check: bool, **kwargs: object
) -> subprocess.CompletedProcess[str]:
    """Run the command the hook sends into the database container on this host.

    Args:
        argv: the ``container exec`` command line.
        check: whether a failed command raises.
        kwargs: what else the hook passes to ``subprocess.run``.
    """
    command = argv[argv.index("psql") :]
    return subprocess.run(
        [str(Path(PG_CTL).with_name("psql")), *command[1:]], check=check, **kwargs
    )


@unittest.skipUnless(PG_CTL, "PostgreSQL server is required")
class TestRbacSync(unittest.TestCase):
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

    def query(self, sql: str, **variables: str) -> list[str]:
        """
        Args:
            sql: statements to run in the PeerTube database.
            variables: psql variables of the statements.

        Returns:
            The lines psql prints.
        """
        return subprocess.run(
            [
                Path(PG_CTL).with_name("psql"),
                "-h",
                self.socket,
                "-U",
                "postgres",
                "-v",
                "ON_ERROR_STOP=1",
                *(f"--set={name}={value}" for name, value in variables.items()),
                "-qtA",
            ],
            input=sql,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()

    def provisioned(self, **addresses: str) -> None:
        """Put the moderator accounts there that the deploy created and nobody used.

        Args:
            addresses: address of each account, by user name.
        """
        self.query(
            """INSERT INTO "user" (username, email, role, "pluginAuth")
            SELECT key, value, 1, :'plugin' FROM json_each_text(:'addresses')""",
            plugin=PLUGIN,
            addresses=json.dumps(addresses),
        )

    def accounts(self) -> list[str]:
        """
        Returns:
            User name, address and role of every account, by user name.
        """
        return self.query('SELECT username, email, role FROM "user" ORDER BY username')

    def sync(self, **members: dict[str, str]) -> list[str]:
        """Run the hook.

        Args:
            members: address by user name for each role group.

        Returns:
            The lines the hook prints.
        """
        environ = {
            **os.environ,
            "PGHOST": self.socket,
            "RBAC_SYNC_CONTAINER_BIN": "container",
            "RBAC_SYNC_CID": "database",
            "PEERTUBE_DB_USER": "postgres",
            "PEERTUBE_DB_NAME": "postgres",
            "PEERTUBE_ROOT_USERNAME": "root",
            "PEERTUBE_RBAC_ROLE_IDS": json.dumps(
                {"administrator": 0, "moderator": 1, "user": 2}
            ),
            "PEERTUBE_OIDC_PLUGIN": PLUGIN,
            "RBAC_MEMBERS": json.dumps(
                {
                    role: [
                        {"username": username, "email": email, "name": username}
                        for username, email in people.items()
                    ]
                    for role, people in members.items()
                }
            ),
        }
        stdout = io.StringIO()
        with contextlib.chdir(SQL_DIR), contextlib.redirect_stdout(stdout):
            sync.main(environ, run=in_database_container)
        return stdout.getvalue().splitlines()

    def test_a_never_used_account_follows_the_address_of_its_member(self) -> None:
        self.query(
            "INSERT INTO \"user\" (username, email, role) VALUES ('alice', 'old@example.invalid', 1)"
        )
        self.assertEqual(
            ["CHANGED alice linked"],
            self.sync(moderator={"alice": "old@example.invalid"}),
        )
        self.provisioned(carol="carol@example.invalid")
        members = {"alice": "new@example.invalid", "carol": "carol@example.invalid"}

        self.assertEqual(["CHANGED alice email"], self.sync(moderator=members))

        self.assertEqual(
            ["alice|new@example.invalid|1", "carol|carol@example.invalid|1"],
            self.accounts(),
        )
        self.assertEqual(["UNCHANGED"], self.sync(moderator=members))

    def test_the_new_holder_of_an_old_address_lends_no_role(self) -> None:
        self.provisioned(alice="team@example.invalid")

        self.assertEqual(
            ["CHANGED alice email"],
            self.sync(
                administrator={"carol": "team@example.invalid"},
                moderator={"alice": "alice@example.invalid"},
            ),
        )

        self.assertEqual(["alice|alice@example.invalid|1"], self.accounts())

    def test_an_address_two_members_share_goes_to_one_account(self) -> None:
        self.provisioned(
            alice="alice@example.invalid",
            bob="bob@example.invalid",
            carol="carol@example.invalid",
        )
        members = {
            "alice": "shared@example.invalid",
            "bob": "Shared@example.invalid",
            "carol": "new@example.invalid",
        }

        self.assertEqual(
            {"CHANGED alice email", "CHANGED carol email"},
            set(self.sync(moderator=members)),
        )

        self.assertEqual(
            [
                "alice|shared@example.invalid|1",
                "bob|bob@example.invalid|1",
                "carol|new@example.invalid|1",
            ],
            self.accounts(),
        )
        self.assertEqual(["UNCHANGED"], self.sync(moderator=members))

    def test_a_member_without_an_address_leaves_the_account_alone(self) -> None:
        self.provisioned(alice="alice@example.invalid")

        self.sync(moderator={"alice": ""})

        self.assertEqual(
            ["alice@example.invalid"], self.query('SELECT email FROM "user"')
        )

    def test_an_account_somebody_signed_in_to_keeps_its_address(self) -> None:
        for signed_in in (
            'UPDATE "user" SET "pluginAuthExternalId" = \'sub-alice\'',
            'UPDATE "user" SET "lastLoginDate" = \'2026-01-01\'',
        ):
            with self.subTest(signed_in=signed_in):
                self.query('DELETE FROM "user"')
                self.provisioned(alice="old@example.invalid")
                self.query(signed_in)

                self.assertEqual(
                    ["UNCHANGED"], self.sync(moderator={"alice": "new@example.invalid"})
                )

                self.assertEqual(["alice|old@example.invalid|1"], self.accounts())

    def test_a_local_account_under_the_name_of_a_member_keeps_its_address(self) -> None:
        self.query(
            "INSERT INTO \"user\" (username, email, role) VALUES ('alice', 'stranger@example.invalid', 2)"
        )

        self.assertEqual(
            ["UNCHANGED"], self.sync(moderator={"alice": "new@example.invalid"})
        )

        self.assertEqual(["alice|stranger@example.invalid|2"], self.accounts())

    def test_an_address_another_account_holds_stays_with_that_account(self) -> None:
        self.provisioned(alice="old@example.invalid")
        self.query(
            "INSERT INTO \"user\" (username, email, role) VALUES ('bob', 'New@example.invalid', 2)"
        )

        self.assertEqual(
            ["UNCHANGED"], self.sync(moderator={"alice": "new@example.invalid"})
        )

        self.assertEqual(
            ["alice|old@example.invalid|1", "bob|New@example.invalid|2"],
            self.accounts(),
        )


if __name__ == "__main__":
    unittest.main()
