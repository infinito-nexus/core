from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from utils.cache.yaml import dump_yaml_str, load_yaml_any

from . import PROJECT_ROOT

DRIFT = "tasks/utils/forms/drift.yml"
_INCLUDES = (
    "include_tasks",
    "import_tasks",
    "ansible.builtin.include_tasks",
    "ansible.builtin.import_tasks",
)
_SET_FACT = ("set_fact", "ansible.builtin.set_fact")
_SECTIONS = ("block", "rescue", "always")
_IDENTIFIER = re.compile(r"\b([a-z][a-z0-9_]*)\b")


def _flat(tasks: list) -> list[dict]:
    """
    Args:
        tasks: a parsed task list, blocks included.

    Returns:
        Every task in run order, the tasks of a block's sections in place of
        the block.
    """
    flat: list[dict] = []
    for task in tasks:
        if not isinstance(task, dict):
            continue
        flat.append(task)
        for section in _SECTIONS:
            if isinstance(task.get(section), list):
                flat.extend(_flat(task[section]))
    return flat


def _includes_drift(task: dict) -> bool:
    return any(DRIFT in str(task.get(key, "")) for key in _INCLUDES)


def _produced(task: dict) -> set[str]:
    """
    Args:
        task: one task of a task file.

    Returns:
        The variables the task registers or sets.
    """
    names = {task["register"]} if isinstance(task.get("register"), str) else set()
    for key in _SET_FACT:
        if isinstance(task.get(key), dict):
            names.update(task[key])
    return names


def _consumed(task: dict) -> set[str]:
    """
    Args:
        task: a task including the drift report.

    Returns:
        The lowercase identifiers its ``vars`` read.
    """
    values = task.get("vars") or {}
    text = " ".join(str(value) for value in values.values())
    return set(_IDENTIFIER.findall(text)) - set(values)


def late_reads(tasks: list) -> list[str]:
    """
    Args:
        tasks: the parsed task list of one file.

    Returns:
        ``<variable> at task <n>`` for every value a drift report reads that
        the same file registers or sets only at or after that report, ``n``
        counting tasks in run order.
    """
    found: list[str] = []
    entries = _flat(tasks)
    for index, task in enumerate(entries):
        if not _includes_drift(task):
            continue
        before = set().union(*(_produced(t) for t in entries[:index]))
        after = set().union(*(_produced(t) for t in entries[index:]))
        found.extend(
            f"{name} at task {index + 1}"
            for name in sorted((_consumed(task) & after) - before)
        )
    return found


def offenders(root: Path) -> list[str]:
    """
    Args:
        root: repository root holding ``roles/``.

    Returns:
        ``<file>: <variable> at task <n>`` for every late read in the tree.
    """
    found: list[str] = []
    for path in sorted(root.glob("roles/*/tasks/**/*.yml")):
        tasks = load_yaml_any(str(path), default_if_missing=[])
        if not isinstance(tasks, list):
            continue
        rel = path.relative_to(root)
        found.extend(f"{rel}: {hit}" for hit in late_reads(tasks))
    return found


class TestFormsDriftReadsBeforeReport(unittest.TestCase):
    def test_every_report_follows_the_read_it_compares(self) -> None:
        found = offenders(PROJECT_ROOT)
        self.assertFalse(
            found,
            f"{DRIFT} reports the fields a write is about to revert from values "
            "the run already read; these reports read a value their file "
            "registers or sets only at or after the report, so the drift they "
            "show is undefined or stale:\n  " + "\n  ".join(found),
        )


class TestLateReadDetection(unittest.TestCase):
    REPORT: ClassVar[dict] = {
        "name": "report",
        "ansible.builtin.include_tasks": f"{{{{ lookup('path_absolute', '{DRIFT}') }}}}",
        "vars": {"forms_drift_current": "{{ app_settings_held.stdout | from_json }}"},
    }
    READ: ClassVar[dict] = {
        "name": "read",
        "ansible.builtin.shell": "app settings get",
        "register": "app_settings_held",
    }
    WRITE: ClassVar[dict] = {
        "name": "write",
        "ansible.builtin.shell": "app settings set",
    }

    def test_a_read_after_the_report_is_reported(self) -> None:
        self.assertEqual(
            ["app_settings_held at task 1"],
            late_reads([self.REPORT, self.READ, self.WRITE]),
        )

    def test_a_read_before_the_report_is_accepted(self) -> None:
        self.assertEqual([], late_reads([self.READ, self.REPORT, self.WRITE]))

    def test_a_value_the_caller_provides_is_accepted(self) -> None:
        self.assertEqual([], late_reads([self.REPORT, self.WRITE]))

    def test_a_set_fact_after_the_report_is_reported(self) -> None:
        late = {"ansible.builtin.set_fact": {"app_settings_held": {}}}
        self.assertEqual(
            ["app_settings_held at task 1"], late_reads([self.REPORT, late])
        )

    def test_a_report_inside_a_block_is_checked_in_run_order(self) -> None:
        block = {"name": "settings", "block": [self.REPORT, self.WRITE]}
        self.assertEqual(
            ["app_settings_held at task 2"], late_reads([block, self.READ])
        )
        self.assertEqual([], late_reads([self.READ, block]))

    def test_the_tree_scan_finds_a_late_read_in_a_fixture_role(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tasks = Path(tmp, "roles", "web-app-x", "tasks")
            tasks.mkdir(parents=True)
            tasks.joinpath("main.yml").write_text(
                dump_yaml_str([self.REPORT, self.READ]), encoding="utf-8"
            )
            self.assertEqual(
                ["roles/web-app-x/tasks/main.yml: app_settings_held at task 1"],
                offenders(Path(tmp)),
            )


if __name__ == "__main__":
    unittest.main()
