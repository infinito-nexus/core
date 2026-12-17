from __future__ import annotations

import copy
import unittest

from ._spec_secrets_wiring import holds, role_tasks

ORCHESTRATE = "01_setup/orchestrate.yml"
OWNED_DIRS = [
    "{{ TEST_E2E_PLAYWRIGHT_STAGE_BASE_DIR }}",
    "{{ TEST_E2E_PLAYWRIGHT_SHARED_DIR }}",
    "{{ TEST_E2E_PLAYWRIGHT_TOOLS_DIR }}",
]
BASE_DIR = {
    "argv": ["mkdir", "-m", "0755", "{{ TEST_E2E_PLAYWRIGHT_STAGE_BASE_DIR }}"],
    "creates": "{{ TEST_E2E_PLAYWRIGHT_STAGE_BASE_DIR }}",
}
MAKERS = ("ansible.builtin.file", "ansible.builtin.command")
FILE_MODULE = {
    "ansible.builtin.file": {
        "path": "{{ TEST_E2E_PLAYWRIGHT_STAGE_BASE_DIR }}",
        "state": "directory",
        "follow": False,
        "mode": "0755",
    }
}
OWNED = {
    "exists": True,
    "isdir": True,
    "islnk": False,
    "uid": 0,
    "wgrp": False,
    "woth": False,
}
SQUATS = {
    "foreign owner": {"uid": 1000},
    "link": {"islnk": True},
    "file": {"isdir": False},
    "group writable": {"wgrp": True},
    "world writable": {"woth": True},
}
ROOT_ONLY = " and playwright_owned.stat.uid == 0"


def squat_violations(tasks: list[dict]) -> list[str]:
    """Check that the run creates the stage base with mkdir, then refuses another user's dirs.

    Args:
        tasks: the parsed orchestrate task file.

    Returns:
        One message per broken expectation.
    """
    problems = []
    create, read, check = tasks[:3]
    if create.get("ansible.builtin.command") != BASE_DIR:
        problems.append("the stage base is not made by a mkdir that never follows")
    if any(maker in task for maker in MAKERS for task in (read, check)):
        return [*problems, "a dir is created between the read and the check"]
    stat = read.get("ansible.builtin.stat", {})
    if stat.get("follow") is not False or read.get("loop") != OWNED_DIRS:
        problems.append("the check does not read the dirs without following a link")
    if check.get("loop") != f"{{{{ {read.get('register')}.results }}}}":
        problems.append("the check does not hold what was read")
    conditions = check.get("ansible.builtin.assert", {}).get("that", [])
    for name, change in SQUATS.items():
        if holds(conditions, playwright_owned={"stat": {**OWNED, **change}}):
            problems.append(f"a {name} dir passes")
    problems.extend(
        f"a {fine} dir is refused"
        for fine in ({"exists": False}, OWNED)
        if not holds(conditions, playwright_owned={"stat": fine})
    )
    return problems


class TestSpecSecretsShared(unittest.TestCase):
    def test_a_squatted_stage_base_shared_or_tools_dir_is_refused(self) -> None:
        self.assertEqual(squat_violations(role_tasks(ORCHESTRATE)), [])


class TestSpecSecretsSharedNegativeControls(unittest.TestCase):
    def test_a_check_that_accepts_another_owner_or_follows_a_link_is_caught(
        self,
    ) -> None:
        tasks = copy.deepcopy(role_tasks(ORCHESTRATE))
        that = tasks[2]["ansible.builtin.assert"]["that"]
        self.assertEqual(that[0].count(ROOT_ONLY), 1)
        that[0] = that[0].replace(ROOT_ONLY, "")
        self.assertIn("a foreign owner dir passes", squat_violations(tasks))
        tasks = copy.deepcopy(role_tasks(ORCHESTRATE))
        tasks[1]["ansible.builtin.stat"]["follow"] = True
        self.assertNotEqual(squat_violations(tasks), [])
        for name, task in {
            "file module": FILE_MODULE,
            "mkdir -p": {
                "ansible.builtin.command": {
                    **BASE_DIR,
                    "argv": ["mkdir", "-p", *BASE_DIR["argv"][1:]],
                }
            },
        }.items():
            with self.subTest(create=name):
                tasks = copy.deepcopy(role_tasks(ORCHESTRATE))
                tasks[0] = task
                self.assertEqual(
                    squat_violations(tasks),
                    ["the stage base is not made by a mkdir that never follows"],
                )
        tasks = copy.deepcopy(role_tasks(ORCHESTRATE))
        tasks.insert(2, tasks.pop(0))
        self.assertIn(
            "a dir is created between the read and the check", squat_violations(tasks)
        )


if __name__ == "__main__":
    unittest.main()
