from __future__ import annotations

import copy
import importlib
import json
import os
import unittest

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text
from utils.cache.yaml import load_yaml_any

_realm_unit = importlib.import_module(
    "roles.web-app-keycloak.tests.unit.python.templates.test_realm_import_json"
)
_realm_lint = importlib.import_module(
    "roles.web-app-keycloak.tests.lint.python.templates.test_realm_import_json"
)
_scope_unit = importlib.import_module(
    "roles.web-app-keycloak.tests.unit.python.test_admin_api_scope"
)
CLIENT_APPS = _realm_lint.CLIENT_APPS
CONTEXT = _realm_unit.CONTEXT
organizations_context = _realm_unit.organizations_context
render = _realm_unit.render
SCOPE = _scope_unit.SCOPE
UTIL = _scope_unit.UTIL
role_var = _scope_unit.role_var

REALM_MANAGEMENT = "realm-management"
ALL_ON = {**organizations_context(True), "KEYCLOAK_USAGE_CLIENT_ENABLED": True}
ADMIN_API_CLIENTS = {
    CONTEXT["KEYCLOAK_USAGE_CLIENT_ID"],
    ALL_ON["KEYCLOAK_WORKSPACE_MEMBERS_CLIENT_ID"],
    ALL_ON["KEYCLOAK_EXPORT_CLIENT_ID"],
}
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


def realm(overrides: dict | None = None) -> dict:
    """
    Args:
        overrides: context values replacing those of CONTEXT.

    Returns:
        The parsed realm import with every client-declaring app.
    """
    return json.loads(render([], client_apps=CLIENT_APPS, overrides=overrides))


def admin_api_clients(realm: dict) -> set[str]:
    """
    Args:
        realm: the parsed realm import.

    Returns:
        The clientIds whose service account holds a realm-management role.
    """
    return {
        user["serviceAccountClientId"]
        for user in realm["users"]
        if "serviceAccountClientId" in user
        and user.get("clientRoles", {}).get(REALM_MANAGEMENT)
    }


def scope_findings(realm: dict) -> list[str]:
    """
    Args:
        realm: the parsed realm import.

    Returns:
        One line per client whose service account holds a realm-management
        role while the client lacks the Admin API scope as a default scope.
    """
    clients = {client["clientId"]: client for client in realm["clients"]}
    return sorted(
        f"{client_id} lacks {SCOPE}"
        for client_id in admin_api_clients(realm)
        if SCOPE not in clients.get(client_id, {}).get("defaultClientScopes", [])
    )


def client_of(realm: dict, client_id: str) -> dict:
    """
    Args:
        realm: the parsed realm import.
        client_id: a clientId of the realm.

    Returns:
        The client representation carrying ``client_id``.
    """
    return next(c for c in realm["clients"] if c["clientId"] == client_id)


class TestAdminApiClientTemplates(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.realm = realm(ALL_ON)

    def test_every_client_with_realm_management_roles_lists_the_scope(self) -> None:
        self.assertEqual(admin_api_clients(self.realm), ADMIN_API_CLIENTS)
        self.assertEqual(scope_findings(self.realm), [])

    def test_dropping_the_scope_from_a_client_fails_the_check(self) -> None:
        for client_id in sorted(ADMIN_API_CLIENTS):
            with self.subTest(client=client_id):
                changed = copy.deepcopy(self.realm)
                client_of(changed, client_id)["defaultClientScopes"].remove(SCOPE)
                self.assertEqual(
                    scope_findings(changed), [f"{client_id} lacks {SCOPE}"]
                )

    def test_a_new_realm_managing_service_account_without_the_scope_fails(self) -> None:
        planted = copy.deepcopy(self.realm)
        planted["clients"].append(
            {"clientId": "planted", "defaultClientScopes": ["basic", "roles"]}
        )
        planted["users"].append(
            {
                "username": "service-account-planted",
                "serviceAccountClientId": "planted",
                "clientRoles": {REALM_MANAGEMENT: ["view-users"]},
            }
        )
        self.assertEqual(scope_findings(planted), [f"planted lacks {SCOPE}"])

    def test_only_the_admin_api_clients_carry_the_scope(self) -> None:
        carriers = {
            client["clientId"]
            for client in self.realm["clients"]
            if SCOPE in client.get("defaultClientScopes", [])
            or SCOPE in client.get("optionalClientScopes", [])
        }
        self.assertEqual(carriers, ADMIN_API_CLIENTS)

    def test_the_realm_import_defines_no_look_alike_scope(self) -> None:
        self.assertNotIn(SCOPE, {scope["name"] for scope in self.realm["clientScopes"]})
        self.assertNotIn(SCOPE, self.realm["defaultDefaultClientScopes"])
        self.assertNotIn(SCOPE, self.realm["defaultOptionalClientScopes"])

    def test_the_role_derives_its_admin_api_clients_from_the_realm(self) -> None:
        for overrides, expected in ((ALL_ON, ADMIN_API_CLIENTS), (None, set())):
            with self.subTest(switches_on=overrides is not None):
                found = role_var(
                    "KEYCLOAK_ADMIN_API_CLIENT_IDS",
                    KEYCLOAK_DICTIONARY_REALM=realm(overrides),
                    KEYCLOAK_ADMIN_API_SCOPE=SCOPE,
                )
                self.assertEqual(set(found), expected)
                self.assertEqual(len(found), len(expected))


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
