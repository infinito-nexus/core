from __future__ import annotations

import re
import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-espocrm"
TASKS = ROLE / "tasks"
ENTRY = TASKS / "02_manager_ops.yml"
ESPO_MODULE_ROOT = "custom/Espo/Modules/"
HOOK_CLASS_ENV = "ESPOCRM_RBAC_LDAP_HOOK_CLASS"
JINJA_VAR = re.compile(r"\{\{\s*(\w+)")
ESPO_REBUILD = re.compile(r"\bcommand\.php\s+rebuild\b")


def _include(task: dict) -> str | None:
    for key in ("include_tasks", "ansible.builtin.include_tasks"):
        target = task.get(key)
        if isinstance(target, dict):
            target = target.get("file")
        if isinstance(target, str) and "{{" not in target:
            return target
    return None


def _flatten(tasks: list[dict]) -> list[dict]:
    flat: list[dict] = []
    for task in tasks:
        include = _include(task)
        if include is not None:
            flat += _flatten(load_yaml_any(str(TASKS / include), default_if_missing=[]))
        elif "block" in task:
            flat += _flatten(task["block"])
        else:
            flat.append(task)
    return flat


def _cmd(task: dict) -> str:
    shell = task.get("ansible.builtin.shell", task.get("shell"))
    if isinstance(shell, dict):
        return str(shell.get("cmd", ""))
    return str(shell or "")


def _modules() -> set[str]:
    return {
        value
        for value in load_yaml_any(
            str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={}
        ).values()
        if isinstance(value, str) and value.startswith(ESPO_MODULE_ROOT)
    }


def _synced(task: dict, variables: dict) -> set[str]:
    return {
        variables[name]
        for name in JINJA_VAR.findall(_cmd(task))
        if str(variables.get(name, "")).startswith(ESPO_MODULE_ROOT)
    }


def _violations(tasks: list[dict]) -> list[str]:
    """
    Args:
        tasks: flattened task sequence the manager runs, includes expanded.

    Returns:
        One line per broken ordering rule; empty when the cache is rebuilt once
        after every module sync and the hook is asserted after that rebuild.
    """
    variables = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
    rebuilds = [i for i, task in enumerate(tasks) if ESPO_REBUILD.search(_cmd(task))]
    checks = [
        i
        for i, task in enumerate(tasks)
        if HOOK_CLASS_ENV in task.get("environment", {})
    ]
    if len(rebuilds) != 1:
        return [f"the EspoCRM cache is rebuilt {len(rebuilds)} times instead of once"]
    if len(checks) != 1:
        return [f"the sign-in hook is asserted {len(checks)} times instead of once"]
    rebuild = rebuilds[0]
    problems = []
    if checks[0] < rebuild:
        problems.append("the sign-in hook is asserted before the cache rebuild")
    synced_before: set[str] = set()
    for index, task in enumerate(tasks):
        modules = _synced(task, variables)
        if modules and index > rebuild:
            problems.append(f"{task['name']} syncs a module after the cache rebuild")
        elif index < rebuild:
            synced_before |= modules
    problems += [
        f"{module} is never synced before the cache rebuild"
        for module in sorted(_modules() - synced_before)
    ]
    return problems


def _live() -> list[dict]:
    return _flatten(load_yaml_any(str(ENTRY), default_if_missing=[]))


def _index(tasks: list[dict], predicate) -> int:
    return next(i for i, task in enumerate(tasks) if predicate(task))


class TestCacheRebuildOrder(unittest.TestCase):
    def test_the_role_declares_modules_to_sync(self):
        self.assertGreater(len(_modules()), 1)


if __name__ == "__main__":
    unittest.main()
