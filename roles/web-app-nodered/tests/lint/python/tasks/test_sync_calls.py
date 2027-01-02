"""A role that hands a sync over runs tasks of other applications, and those have to work on their own containers.

The stage enters every role with its application_id as a parameter of the include. Such a parameter reaches everything
below and beats vars/main.yml of a role called from there, which then looks for its containers in the settings of the
caller.
"""

from __future__ import annotations

import unittest
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

ROLES = PROJECT_ROOT / "roles"
ENGINE = "web-app-nodered"
FOR_OTHER_APPLICATIONS = {"utils/integration.yml", "utils/subscription.yml"}


def _tasks(entries: list) -> Iterator[dict]:
    for task in entries or []:
        yield task
        for branch in ("block", "rescue", "always"):
            yield from _tasks(task.get(branch))


def _calls() -> Iterator[tuple[Path, str, str, str | None]]:
    """
    Returns:
        The file, the called role, its task file and the id the call names, per call of the engine or of a task file
        another application serves the syncs with.
    """
    for path in sorted(ROLES.glob("*/tasks/**/*.yml")):
        for task in _tasks(load_yaml_any(path)):
            call = task.get("ansible.builtin.include_role") or {}
            role, part = call.get("name"), call.get("tasks_from")
            if part and (role == ENGINE or part in FOR_OTHER_APPLICATIONS):
                named = (task.get("vars") or {}).get("application_id")
                yield path.relative_to(ROLES), role, part, named


class TestSyncCalls(unittest.TestCase):
    def test_every_call_names_the_application_it_works_on(self) -> None:
        calls = list(_calls())
        self.assertGreater(len(calls), len(FOR_OTHER_APPLICATIONS))
        for path, role, part, named in calls:
            with self.subTest(file=str(path), role=role, tasks=part):
                self.assertEqual(named, role)


if __name__ == "__main__":
    unittest.main()
