from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

TASKS = PROJECT_ROOT / "roles" / "sys-front-inj-design" / ROLE_FILE_TASKS_MAIN


def _position(tasks, predicate):
    positions = [index for index, task in enumerate(tasks) if predicate(task)]
    if len(positions) != 1:
        raise LookupError(f"expected one matching task, found {positions}")
    return positions[0]


class TestTheStateIsRecordedAfterTheSheetIsApplied(unittest.TestCase):
    def test_the_record_follows_the_write_and_the_removal(self) -> None:
        tasks = load_yaml_any(str(TASKS))
        write = _position(tasks, lambda task: "stack_host_copy" in task)
        removal = _position(tasks, lambda task: "ansible.builtin.file" in task)
        record = _position(
            tasks,
            lambda task: "set_fact" in task and "design_css_states" in task["set_fact"],
        )
        self.assertLess(write, record)
        self.assertLess(removal, record)


if __name__ == "__main__":
    unittest.main()
