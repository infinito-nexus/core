from __future__ import annotations

import importlib
import json
import os
import unittest

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text
from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-keycloak.test_admin_api_scope"
)
UTIL = _unit.UTIL
REALM_MANAGEMENT = "realm-management"
UTIL_REF = "utils/admin_api_scope.yml"
ROUTINES = (
    PROJECT_ROOT / "roles/web-app-keycloak/tasks/03_manager_ops/update_routines.yml"
)
OPENTALK = PROJECT_ROOT / "roles/web-app-opentalk/tasks/02_keycloak_client.yml"
ROLES_DIR = f"{PROJECT_ROOT / 'roles'}{os.sep}"
COMMAND_MODULES = (
    "ansible.builtin.shell",
    "shell",
    "ansible.builtin.command",
    "command",
)
INCLUDE_ROLE = ("ansible.builtin.include_role", "include_role")
INCLUDE_TASKS = ("ansible.builtin.include_tasks", "include_tasks")


def every_task(tasks):
    """
    Args:
        tasks: a task list.

    Returns:
        Every task of the list, the tasks of its blocks included.
    """
    for task in tasks or []:
        if not isinstance(task, dict):
            continue
        yield task
        for section in ("block", "rescue", "always"):
            yield from every_task(task.get(section))


def command_text(task: dict) -> str:
    """
    Args:
        task: one task.

    Returns:
        The command text of a shell or command task, else an empty string.
    """
    for module in COMMAND_MODULES:
        params = task.get(module)
        if isinstance(params, dict):
            return json.dumps(params)
        if params is not None:
            return str(params)
    return ""


def grants_realm_management(task: dict) -> bool:
    """
    Args:
        task: one task.

    Returns:
        Whether the task maps realm-management roles onto a service account.
    """
    text = command_text(task)
    return all(
        marker in text for marker in ("add-roles", REALM_MANAGEMENT, "service-account-")
    )


def assigns_scope(task: dict) -> bool:
    """
    Args:
        task: one task.

    Returns:
        Whether the task runs the Admin API scope routine of web-app-keycloak.
    """
    for module in INCLUDE_ROLE:
        params = task.get(module)
        if isinstance(params, dict) and params.get("tasks_from") == UTIL_REF:
            return params.get("name") == "web-app-keycloak"
    return any(str(task.get(module, "")).endswith(UTIL_REF) for module in INCLUDE_TASKS)


def guard_findings(files: dict[str, list]) -> list[str]:
    """
    Args:
        files: task lists by file name.

    Returns:
        The files that map realm-management roles onto a service account
        without running the Admin API scope routine.
    """
    findings = []
    for name, tasks in sorted(files.items()):
        flat = list(every_task(tasks))
        if any(map(grants_realm_management, flat)) and not any(
            map(assigns_scope, flat)
        ):
            findings.append(name)
    return findings


def role_task_files() -> dict[str, list]:
    """
    Returns:
        Every role task file that names ``add-roles``, by its path below the project.
    """
    return {
        os.path.relpath(path, PROJECT_ROOT): load_yaml_any(path)
        for path in iter_project_files(extensions=(".yml",))
        if path.startswith(ROLES_DIR)
        and f"{os.sep}tasks{os.sep}" in path
        and "add-roles" in read_text(path)
    }


class TestAdminApiScopeRoutine(unittest.TestCase):
    def test_the_routine_only_reads_and_assigns(self) -> None:
        verbs = {
            command_text(task).split("}}", 1)[1].split()[0]
            for task in every_task(load_yaml_any(str(UTIL)))
            if command_text(task)
        }
        self.assertEqual(verbs, {"get", "update"})


class TestAdminApiScopeCallers(unittest.TestCase):
    def test_the_realm_check_runs_before_the_settings_converge(self) -> None:
        routines = load_yaml_any(str(ROUTINES))
        includes = [str(task.get("include_tasks", "")) for task in routines]
        check = next(i for i, path in enumerate(includes) if path.endswith(UTIL_REF))
        settings = next(i for i, path in enumerate(includes) if "01_settings" in path)
        self.assertLess(check, settings)
        task = routines[check]
        self.assertEqual(task["vars"]["keycloak_admin_api_clients"], [])
        self.assertEqual(
            task["vars"]["keycloak_admin_api_kcadm"], "{{ KEYCLOAK_EXEC_KCADM }}"
        )
        self.assertEqual(task["when"], "KEYCLOAK_ADMIN_API_CLIENT_IDS | length > 0")

    def test_opentalk_assigns_the_scope_after_granting_its_roles(self) -> None:
        tasks = load_yaml_any(str(OPENTALK))
        grant = next(i for i, t in enumerate(tasks) if grants_realm_management(t))
        assign = next(i for i, t in enumerate(tasks) if assigns_scope(t))
        self.assertLess(grant, assign)


class TestRealmManagementGrantGuard(unittest.TestCase):
    def test_every_service_account_grant_assigns_the_scope(self) -> None:
        files = role_task_files()
        granting = [
            name
            for name, tasks in files.items()
            if any(map(grants_realm_management, every_task(tasks)))
        ]
        self.assertTrue(granting)
        self.assertEqual(guard_findings(files), [])

    def test_a_grant_without_the_scope_is_caught(self) -> None:
        tasks = load_yaml_any(str(OPENTALK))
        grant = next(t for t in tasks if grants_realm_management(t))
        assign = next(t for t in tasks if assigns_scope(t))
        self.assertEqual(guard_findings({"planted.yml": [grant]}), ["planted.yml"])
        self.assertEqual(
            guard_findings({"planted.yml": [{"block": [grant]}]}), ["planted.yml"]
        )
        self.assertEqual(guard_findings({"planted.yml": [grant, assign]}), [])


if __name__ == "__main__":
    unittest.main()
