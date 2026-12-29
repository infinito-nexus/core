# covers: roles/sys-ctl-mtn-mailbox-watch/** roles/sys-ctl-mtn-mailbox-watch/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/svc-db-openldap/tasks/00_core.yml roles/svc-db-openldap/tasks/08_standalone.yml roles/sys-service/vars/main.yml
from __future__ import annotations

import unittest
from typing import Any, ClassVar

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template
from jinja2 import Environment, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLES = PROJECT_ROOT / "roles"
ROLE_NAME = "sys-ctl-mtn-mailbox-watch"
ROLE = ROLES / ROLE_NAME
OPENLDAP_TASKS = ROLES / "svc-db-openldap" / "tasks"
OPENLDAP_CORE_FILES = ("00_core.yml", "08_standalone.yml")
VERSION_SUFFIX = ".1.2.3.infinito.nexus"


def _trust(value: Any) -> Any:
    if isinstance(value, str):
        return trust_as_template(value)
    if isinstance(value, list):
        return [_trust(item) for item in value]
    return value


def _trusted(path) -> dict[str, Any]:
    return {key: _trust(value) for key, value in load_yaml_any(str(path)).items()}


def _conditions(task: dict[str, Any]) -> list[str]:
    when = task.get("when", [])
    return [when] if isinstance(when, str) else list(when)


def _flatten(tasks: list[dict[str, Any]], inherited: list[str]) -> list[tuple]:
    """
    Args:
        tasks: a task list, blocks included.
        inherited: the conditions of the enclosing blocks.

    Returns:
        Every leaf task with all conditions it runs under.
    """
    leaves = []
    for task in tasks:
        conditions = [*inherited, *_conditions(task)]
        if "block" in task:
            leaves.extend(_flatten(task["block"], conditions))
        else:
            leaves.append((task, conditions))
    return leaves


def watch_entry_points(mailbox: bool) -> set[str]:
    """
    Args:
        mailbox: OPENLDAP_EMAIL_MAILBOX, true for the mailbox policy.

    Returns:
        The task files of the mailbox watch that svc-db-openldap runs under it.
    """
    env = Environment(autoescape=select_autoescape(default_for_string=False))
    env.filters["bool"] = bool
    loaded = set()
    core = [
        task
        for name in OPENLDAP_CORE_FILES
        for task in load_yaml_any(str(OPENLDAP_TASKS / name))
    ]
    for task, conditions in _flatten(core, []):
        include = task.get("ansible.builtin.include_role") or task.get("include_role")
        if not include or include.get("name") != ROLE_NAME:
            continue
        if all(
            env.compile_expression(condition)(OPENLDAP_EMAIL_MAILBOX=mailbox)
            for condition in conditions
        ):
            loaded.add(include.get("tasks_from", "main.yml"))
    return loaded


class TestPolicySelectsTheWatchEntry(unittest.TestCase):
    def test_the_mailbox_policy_installs_the_watch_only(self) -> None:
        self.assertEqual(watch_entry_points(True), {"main.yml"})

    def test_the_external_policy_retires_the_watch_only(self) -> None:
        self.assertEqual(watch_entry_points(False), {"retire.yml"})


class TestRetireRemovesWhatTheInstallWrote(unittest.TestCase):
    variables: ClassVar[dict[str, Any]]
    tasks: ClassVar[list[tuple]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.variables = {
            **_trusted(PROJECT_ROOT / "group_vars" / "all" / "05_paths.yml"),
            **_trusted(ROLES / "sys-service" / ROLE_FILE_VARS_MAIN),
            **_trusted(ROLE / ROLE_FILE_VARS_MAIN),
            "SYS_SERVICE_VERSION_SUFFIX": VERSION_SUFFIX,
        }
        cls.tasks = _flatten(load_yaml_any(str(ROLE / "tasks" / "retire.yml")), [])

    def _render(self, expression: str) -> Any:
        templar = Templar(loader=DataLoader(), variables=self.variables)
        return templar.template(trust_as_template(expression))

    def _modules(self, name: str) -> list[dict[str, Any]]:
        return [
            self._render_args(task[f"ansible.builtin.{name}"])
            for task, _ in self.tasks
            if f"ansible.builtin.{name}" in task
        ]

    def _render_args(self, args: dict[str, Any]) -> dict[str, Any]:
        return {
            key: self._render(value) if isinstance(value, str) else value
            for key, value in args.items()
        }

    def test_the_unit_sys_service_installed_is_stopped_and_disabled(self) -> None:
        stopped = [
            args["name"]
            for args in self._modules("systemd")
            if args.get("state") == "stopped" and args.get("enabled") is False
        ]
        self.assertEqual(stopped, [self._render("{{ system_service_name }}")])

    def test_the_unit_file_and_the_script_dir_are_deleted(self) -> None:
        deleted = {
            args["path"]
            for args in self._modules("file")
            if args.get("state") == "absent"
        }
        installed_unit = self._render(
            "{{ [ system_service_unit_dir, system_service_name ] | path_join }}"
        )
        self.assertIn(installed_unit, deleted)
        self.assertIn(self._render("{{ system_service_script_dir }}"), deleted)

    def test_systemd_reloads_after_the_unit_file_is_gone(self) -> None:
        self.assertIn(
            True, [args.get("daemon_reload") for args in self._modules("systemd")]
        )


if __name__ == "__main__":
    unittest.main()
