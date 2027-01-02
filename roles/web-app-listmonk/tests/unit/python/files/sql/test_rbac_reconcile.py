from __future__ import annotations

import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterator

ROLE_DIR = PROJECT_ROOT / "roles/web-app-listmonk"
SQL = Path(__file__).with_name("fixtures")
ADMINISTRATOR = "administrator@example.org"
MEMBER = "member@example.org"
LEAVER = "leaver@example.org"
DISABLED = "disabled@example.org"
ROBOT = "robot@example.org"
DIALECT = (
    (r"(?m)^RETURNING [^;]*", ""),
    (r"UPDATE (\w+) (\w)\n", r"UPDATE \1 AS \2\n"),
    (r"lower\(p\) FROM json_array_elements_text\(", "lower(p.value) FROM json_each("),
    (r":'(\w+)'(::json)?", r":\1"),
    (r"(\w+)::text", r"CAST(\1 AS TEXT)"),
)


def environment() -> dict[str, str]:
    """
    Returns:
        The rbac_sync_env of tasks/04_rbac.yml, rendered with the role's vars.
    """
    variables = load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))
    task = load_yaml_any(str(ROLE_DIR / "tasks/04_rbac.yml"))[0]
    jinja = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    jinja.filters["to_json"] = json.dumps
    facts = {
        **variables,
        "application_id": "web-app-listmonk",
        "LISTMONK_ADMIN_USERNAME": "administrator",
        "lookup": lambda *_terms: {"email": ADMINISTRATOR},
    }
    return {
        name: jinja.from_string(value).render(**facts)
        for name, value in task["vars"]["rbac_sync_env"].items()
    }


def steps() -> Iterator[str]:
    """
    Returns:
        Each psql command and each SQL statement of the script.
    """
    script = read_text(str(ROLE_DIR / "files/sql/rbac_reconcile.sql"))
    lines: list[str] = []
    for line in re.sub(r"(?s)DO \$\$.*?\$\$;", "", script).splitlines():
        lines.append(line)
        if line.startswith("\\") or line.endswith(";"):
            yield "\n".join(lines).strip()
            lines.clear()


def translated(statement: str) -> str:
    """
    Args:
        statement: an SQL statement of the script.

    Returns:
        The statement for SQLite; the two tables of the directory come from fixtures.
    """
    table = re.match(r"CREATE TEMP TABLE rbac_(roles|wanted)\b", statement)
    if table:
        return read_text(str(SQL / "rbac" / f"{table[1]}.sql"))
    for pattern, replacement in DIALECT:
        statement = re.sub(pattern, replacement, statement)
    return statement


class TestRbacReconcile(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "listmonk.db"
        self.database = sqlite3.connect(self.path)
        self.addCleanup(self.database.close)
        self.database.executescript(read_text(str(SQL / "listmonk.sql")))

    def sync(self, **members: list[str]) -> bool:
        """
        Args:
            members: per role group the emails of its members.

        Returns:
            Whether the script reports a change.
        """
        groups = {
            role: [
                {"username": email.split("@")[0], "email": email} for email in emails
            ]
            for role, emails in members.items()
        }
        given = {**environment(), "RBAC_MEMBERS": json.dumps(groups)}
        values: dict[str, object] = {}
        session = sqlite3.connect(self.path)
        cursor = session.cursor()
        try:
            for step in steps():
                command, *words = step.split()
                if command == "\\getenv":
                    values[words[0]] = given[words[1]]
                elif command == "\\set":
                    values[words[0]] = cursor.rowcount
                else:
                    cursor.execute(translated(step), values)
            rows = cursor.fetchall()
            self.blocked = [
                reason for (reason,) in cursor.execute("SELECT * FROM rbac_blocked")
            ]
            session.commit()
        finally:
            session.close()
        return rows != [("UNCHANGED",)]

    def account(self, email: str) -> tuple:
        query = read_text(str(SQL / "account.sql"))
        return self.database.execute(query, {"email": email}).fetchone()

    def sessions(self, email: str) -> int:
        query = read_text(str(SQL / "sessions.sql"))
        return self.database.execute(query, {"email": email}).fetchone()[0]

    def test_an_account_outside_the_role_groups_keeps_no_role_and_no_session(
        self,
    ) -> None:
        self.sync(manager=[MEMBER])
        for email in (LEAVER, DISABLED):
            with self.subTest(email=email):
                status, role, permissions, list_role = self.account(email)
                self.assertEqual(status, "disabled")
                self.assertNotIn(role, ("Super Admin", "manager", "viewer"))
                self.assertEqual(permissions, "{}")
                self.assertIsNone(list_role)
                self.assertEqual(self.sessions(email), 0)

    def test_every_other_account_keeps_its_role_and_its_session(self) -> None:
        self.sync(manager=[MEMBER])
        self.assertEqual(self.account(ADMINISTRATOR)[:2], ("enabled", "Super Admin"))
        self.assertEqual(self.sessions(ADMINISTRATOR), 1)
        self.assertEqual(self.account(MEMBER)[:2], ("enabled", "manager"))
        self.assertEqual(self.account(MEMBER)[3], "newsletter")
        self.assertEqual(self.sessions(MEMBER), 1)
        self.assertEqual(self.account(ROBOT)[:2], ("enabled", "manager"))

    def test_a_second_run_changes_nothing(self) -> None:
        self.assertTrue(self.sync(manager=[MEMBER]))
        before = list(self.database.iterdump())
        self.assertFalse(self.sync(manager=[MEMBER]))
        self.assertEqual(list(self.database.iterdump()), before)

    def test_an_account_that_joins_a_role_group_again_gets_its_role(self) -> None:
        self.sync(manager=[MEMBER])
        self.assertTrue(self.sync(manager=[MEMBER], viewer=[LEAVER]))
        status, role, permissions, _ = self.account(LEAVER)
        self.assertEqual((status, role), ("enabled", "viewer"))
        self.assertIn("lists:get_all", permissions)

    def test_a_member_whose_user_name_is_taken_learns_which_account_holds_it(
        self,
    ) -> None:
        self.sync(manager=[MEMBER])
        self.assertEqual(self.blocked, [])

        self.sync(manager=["leaver@elsewhere.example", MEMBER])

        (reason,) = self.blocked
        self.assertIn("member leaver: user account leaver holds", reason)
        self.assertNotIn("@", reason)

    def test_a_member_whose_address_belongs_to_a_robot_learns_which_one(self) -> None:
        self.sync(manager=[MEMBER, ROBOT])

        (reason,) = self.blocked
        self.assertIn("api account robot holds", reason)
        self.assertNotIn("@", reason)


if __name__ == "__main__":
    unittest.main()
