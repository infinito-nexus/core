from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

SQL = (
    PROJECT_ROOT
    / "roles"
    / "web-app-semaphore"
    / "files"
    / "sql"
    / "rbac"
    / "reconcile.sql"
)
RBAC_TASKS = PROJECT_ROOT / "roles" / "web-app-semaphore" / "tasks" / "03_rbac.yml"
DROPPED_TABLES = frozenset(
    {"project__user", "project__user_old", "role_old", "project__template_role_old"}
)


def statements(text):
    return [part.strip() for part in re.split(r"\\set \w+ :ROW_COUNT", text)]


def dropped_schema_findings(sql):
    """Return every name the reconcile uses that the Semaphore schema dropped.

    Args:
        sql: the reconcile script.

    Returns:
        One finding per dropped ``public`` table, and one when a membership row is
        read through its dropped ``role`` column instead of ``role_id``.
    """
    named = set(re.findall(r"\bpublic\.(\w+)", sql))
    findings = [f"table {table} is dropped" for table in sorted(named & DROPPED_TABLES)]
    if re.search(r"\bgranted\.role\b", sql):
        findings.append("membership rows carry role_id, not role")
    return findings


class ReconcileSqlLintTests(unittest.TestCase):
    def setUp(self):
        self.text = read_text(str(SQL))
        self.counters = re.findall(r"\\set (\w+) :ROW_COUNT", self.text)

    def test_the_unchanged_line_sums_every_counter(self):  # nocheck: test.text-presence -- invariant over every ROW_COUNT counter of the script  # fmt: skip
        unchanged = self.text[self.text.index("SELECT 'UNCHANGED'") :]
        self.assertTrue(self.counters)
        self.assertEqual(len(self.counters), len(set(self.counters)))
        for counter in self.counters:
            with self.subTest(counter=counter):
                self.assertIn(f":{counter}", unchanged)

    def test_the_reconcile_names_nothing_the_schema_dropped(self):
        self.assertEqual(dropped_schema_findings(self.text), [])

    def test_negative_control_the_dropped_membership_table_is_reported(self):
        stale = self.text.replace(
            "public.project__user_role", "public.project__user"
        ).replace("granted.role_id", "granted.role")
        self.assertEqual(
            dropped_schema_findings(stale),
            [
                "table project__user is dropped",
                "membership rows carry role_id, not role",
            ],
        )


class ReconcileSqlTests(unittest.TestCase):
    def setUp(self):
        self.text = read_text(str(SQL))

    def test_every_variable_the_file_reads_is_passed_by_the_hook(self):
        tasks = read_text(str(RBAC_TASKS))
        for variable in re.findall(r"\\getenv \w+ (\w+)", self.text):
            with self.subTest(variable=variable):
                self.assertRegex(tasks, rf"\b{variable}\b")

    def test_every_write_reports_what_it_changed(self):  # nocheck: test.text-presence -- invariant over every statement of the script  # fmt: skip
        for statement in statements(self.text)[:-1]:
            with self.subTest(statement=statement[:60]):
                self.assertRegex(statement, r"(RETURNING|SELECT) 'CHANGED ")


if __name__ == "__main__":
    unittest.main()
