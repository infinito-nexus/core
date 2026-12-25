# covers: roles/web-app-snipe-it/** roles/web-app-snipe-it/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import copy
import re
import unittest
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT
from utils.cache.users import get_user_defaults
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_USERS, ROLE_FILE_VARS_MAIN

if TYPE_CHECKING:
    from pathlib import Path

ROLE = PROJECT_ROOT / "roles/web-app-snipe-it"
RBAC_TASKS = ROLE / "tasks/06_rbac.yml"
WEB_USER = "SNIPE_IT_WEB_USER"
WEB_USER_LOOKUP = re.compile(r"\{\{ lookup\('users', '([^']+)'\)\.username \}\}")
CONVERGE_EXEC = "container exec -i {{ SNIPE_IT_LOCAL_CID | quote }} sh -s --"
CONVERGE_ARGS = (
    "{{ SNIPE_IT_WEB_USER | quote }} {{ SNIPE_IT_LDAP_LOG_PATH | quote }} "
    "{{ SNIPE_IT_FILE_CACHE_PATH | quote }}"
)
CONVERGE_SCRIPT = re.compile(r"^\{\{ lookup\('file', '([^']+)'\) \}\}$")
STACK_HOST_GATE = "IS_STACK_HOST | bool"


def _converge_index(tasks: list[dict]) -> int | None:
    return next(
        (
            index
            for index, task in enumerate(tasks)
            if CONVERGE_EXEC in task.get("ansible.builtin.shell", {}).get("cmd", "")
        ),
        None,
    )


def _hook_index(tasks: list[dict]) -> int | None:
    return next(
        (
            index
            for index, task in enumerate(tasks)
            if "rbac_sync_script" in task.get("vars", {})
        ),
        None,
    )


def ldap_log_converge_problems(tasks: list[dict]) -> list[str]:
    """
    Args:
      tasks: the tasks of tasks/06_rbac.yml.

    Returns:
      Why an ldap.log or a file cache entry a root hook left behind would still
      block the web user's sync: no converge step, one after the hook, one off
      the stack host, one that hands them to another user or reports a change
      it did not make.
    """
    converge = _converge_index(tasks)
    if converge is None:
        return ["no task hands an existing ldap.log to the web user"]
    task = tasks[converge]
    problems = []
    hook = _hook_index(tasks)
    if hook is None or converge > hook:
        problems.append("the ldap.log owner converges after the hook registers")
    if STACK_HOST_GATE not in str(task.get("when", "")):
        problems.append("the container exec is not gated on the stack host")
    if CONVERGE_ARGS not in task["ansible.builtin.shell"]["cmd"]:
        problems.append(
            "the converge does not hand ldap.log and the file cache to the web user"
        )
    if task.get("changed_when") != f"{task.get('register')}.stdout | trim == 'changed'":
        problems.append("the converge reports a change it did not make")
    return problems


def _rbac_tasks() -> list[dict]:
    return load_yaml_any(str(RBAC_TASKS), default_if_missing=[])


def _converge_script() -> Path:
    tasks = _rbac_tasks()
    stdin = tasks[_converge_index(tasks)]["args"]["stdin"]
    return ROLE / "files" / CONVERGE_SCRIPT.match(stdin).group(1)


class TestLdapLogConverge(unittest.TestCase):
    def test_an_existing_ldap_log_is_handed_to_the_web_user_before_the_hook(
        self,
    ) -> None:
        self.assertEqual([], ldap_log_converge_problems(_rbac_tasks()))

    def test_negative_control_a_converge_after_the_hook_is_rejected(self) -> None:
        tasks = _rbac_tasks()
        reordered = [tasks[_hook_index(tasks)], tasks[_converge_index(tasks)]]
        self.assertEqual(
            ["the ldap.log owner converges after the hook registers"],
            ldap_log_converge_problems(reordered),
        )

    def test_negative_control_an_ungated_converge_is_rejected(self) -> None:
        tasks = copy.deepcopy(_rbac_tasks())
        tasks[_converge_index(tasks)].pop("when")
        self.assertEqual(
            ["the container exec is not gated on the stack host"],
            ldap_log_converge_problems(tasks),
        )

    def test_negative_control_a_missing_converge_is_rejected(self) -> None:
        tasks = _rbac_tasks()
        self.assertEqual(
            ["no task hands an existing ldap.log to the web user"],
            ldap_log_converge_problems([tasks[_hook_index(tasks)]]),
        )


class TestWebUser(unittest.TestCase):
    def test_the_web_user_is_a_container_user_the_role_declares(self) -> None:
        declared = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))[WEB_USER]
        lookup = WEB_USER_LOOKUP.fullmatch(declared)
        self.assertIsNotNone(lookup, declared)
        key = lookup.group(1)
        self.assertIn(key, load_yaml_any(str(ROLE / ROLE_FILE_META_USERS)))
        self.assertTrue(get_user_defaults()[key]["username"])


if __name__ == "__main__":
    unittest.main()
