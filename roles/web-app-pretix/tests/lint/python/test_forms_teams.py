from __future__ import annotations

import ast
import unittest

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_FORMS

ROLE = PROJECT_ROOT / "roles" / "web-app-pretix"
FORMS = ROLE / ROLE_FILE_META_FORMS
TEAMS_TASKS = ROLE / "tasks" / "utils" / "rbac_teams.yml"
RBAC_SCRIPT = ROLE / "files" / "python" / "rbac_teams.py"
READ = ROLE / "files" / "sql" / "select-teams.sql"
DRIFT = "tasks/utils/forms/drift.yml"
SYNC = "tasks/utils/rbac/sync.yml"


def _managed() -> tuple:
    tree = ast.parse(read_text(str(RBAC_SCRIPT)))
    return next(
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(getattr(target, "id", None) == "MANAGED" for target in node.targets)
    )


def _steps(path) -> list[dict]:
    """Args:
    path: a task file whose blocks hold no condition of their own children.

    Returns:
    the tasks in run order, each block child carrying the condition of its block.
    """
    return [
        {**step, "when": task["when"]} if "block" in task else step
        for task in DataLoader().load_from_file(str(path), trusted_as_template=True)
        for step in task.get("block", [task])
    ]


def _include_index(tasks: list[dict], path: str) -> int:
    return next(
        index
        for index, task in enumerate(tasks)
        if path in str(task.get("ansible.builtin.include_tasks", ""))
    )


class TestTheFormsFileDeclaresTheManagedTeams(unittest.TestCase):
    def test_each_form_declares_exactly_the_fields_the_converge_writes(self):
        forms = load_yaml_any(str(FORMS))
        teams = [name for name in forms if name.startswith("team_")]
        self.assertTrue(teams)
        for form in teams:
            with self.subTest(form=form):
                self.assertEqual(set(_managed()), set(forms[form]["fields"]))


class TestTheDeployReportsBeforeItConverges(unittest.TestCase):
    def test_the_teams_are_read_and_reported_before_the_sync(self):
        tasks = _steps(TEAMS_TASKS)
        read = next(
            index
            for index, task in enumerate(tasks)
            if READ.name in str(task.get("database_query", {}).get("query_file", ""))
        )
        report = _include_index(tasks, DRIFT)
        sync = _include_index(tasks, SYNC)
        self.assertLess(read, report)
        self.assertLess(report, sync)
        self.assertEqual(tasks[read]["when"], tasks[report]["when"])


if __name__ == "__main__":
    unittest.main()
