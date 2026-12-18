# covers: roles/sys-svc-app-control/** tests/unit/*/roles/sys-svc-app-control/** utils/** group_vars/** plugins/** library/** templates/** roles/user-root/tasks/00_core.yml
from __future__ import annotations

import stat
import unittest
from pathlib import PurePosixPath

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.templating.ansible import _trust_as_template

PATHS = PROJECT_ROOT / "group_vars/all/05_paths.yml"
APP_CONTROL_VARS = PROJECT_ROOT / "roles/sys-svc-app-control" / ROLE_FILE_VARS_MAIN
APP_CONTROL_CORE = PROJECT_ROOT / "roles/sys-svc-app-control/tasks/00_core.yml"
DIRECTORY_TASKS = (
    PROJECT_ROOT / "roles/user-root/tasks/00_core.yml",
    APP_CONTROL_CORE,
)
DIRECTORY_EXPRESSIONS = ("{{ DIR_SCRIPTS_ROOT }}", "{{ APP_CONTROL_LIB_DIR }}")
SCRIPTS_ROOT_LIB_DIR = "{{ [ DIR_SCRIPTS_ROOT, 'sys-svc-app-control' ] | path_join }}"
FILE_MODULES = ("file", "ansible.builtin.file")


def _trusted(value: object) -> object:
    if isinstance(value, dict):
        return {key: _trusted(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_trusted(item) for item in value]
    return _trust_as_template(value)


def _variables(**overrides: str) -> dict:
    """
    Args:
      overrides: variables replaced by a template of their own.

    Returns:
      The real path and app-control variables the deploy renders with.
    """
    variables = {"SOFTWARE_DOMAIN": "infinito.nexus"}
    for source in (PATHS, APP_CONTROL_VARS):
        variables.update(
            {
                name: _trusted(value)
                for name, value in load_yaml_any(str(source)).items()
                if name.isupper()
            }
        )
    variables.update(
        {name: _trust_as_template(value) for name, value in overrides.items()}
    )
    return variables


def _render(expression: str, variables: dict) -> str:
    templar = Templar(loader=DataLoader(), variables=variables)
    return str(templar.template(_trust_as_template(expression)))


def _file_tasks(path) -> list[dict]:
    return [
        {**task, "module": task[module]}
        for task in load_yaml_any(str(path))
        for module in FILE_MODULES
        if isinstance(task.get(module), dict)
    ]


def _declared_directory_modes(variables: dict) -> dict[str, int]:
    """
    Args:
      variables: the variables the task paths render with.

    Returns:
      The mode each deploy task gives a directory on the way to app-control.
    """
    declared = {}
    for path in DIRECTORY_TASKS:
        for task in _file_tasks(path):
            module = task["module"]
            if module.get("state") != "directory":
                continue
            paths = (
                task.get("loop", [])
                if module["path"] == "{{ item }}"
                else [module["path"]]
            )
            for expression in paths:
                if expression in DIRECTORY_EXPRESSIONS:
                    rendered = _render(expression, variables).rstrip("/")
                    declared[rendered] = int(module["mode"], 8)
    return declared


def _linked_entry(variables: dict) -> str:
    binary = _render("{{ BIN_APP_CONTROL }}", variables)
    for task in _file_tasks(APP_CONTROL_CORE):
        module = task["module"]
        if (
            module.get("state") == "link"
            and _render(module["dest"], variables) == binary
        ):
            return _render(module["src"], variables)
    raise AssertionError(f"{APP_CONTROL_CORE} links no {{{{ BIN_APP_CONTROL }}}}")


def _closed_to_others(variables: dict) -> list[str]:
    """
    Args:
      variables: the variables the deploy renders with.

    Returns:
      Every directory the forced command of the runner account cannot traverse.
    """
    declared = _declared_directory_modes(variables)
    entry = PurePosixPath(_linked_entry(variables))
    return [
        str(directory)
        for directory in reversed(entry.parents)
        if str(directory) in declared and not declared[str(directory)] & stat.S_IXOTH
    ]


class TestTheRunnerAccountReachesAppControl(unittest.TestCase):
    def test_no_directory_on_the_way_to_the_entry_is_closed_to_the_runner_account(self):
        self.assertEqual(_closed_to_others(_variables()), [])

    def test_the_deploy_declares_the_mode_of_the_lib_dir(self):
        variables = _variables()
        declared = _declared_directory_modes(variables)

        self.assertIn(_render("{{ APP_CONTROL_LIB_DIR }}", variables), declared)

    def test_the_entry_runs_and_every_module_reads_for_the_runner_account(self):
        modules = {
            module["file"]: int(module["mode"], 8)
            for module in load_yaml_any(str(APP_CONTROL_VARS))["APP_CONTROL_MODULES"]
        }
        entry = PurePosixPath(_linked_entry(_variables())).name

        self.assertTrue(modules[entry] & stat.S_IXOTH)
        self.assertEqual(
            [name for name, mode in modules.items() if not mode & stat.S_IROTH], []
        )

    def test_a_lib_dir_under_the_scripts_root_is_closed_to_the_runner_account(self):
        variables = _variables(APP_CONTROL_LIB_DIR=SCRIPTS_ROOT_LIB_DIR)

        self.assertEqual(
            _closed_to_others(variables),
            [_render("{{ DIR_SCRIPTS_ROOT }}", variables).rstrip("/")],
        )


if __name__ == "__main__":
    unittest.main()
