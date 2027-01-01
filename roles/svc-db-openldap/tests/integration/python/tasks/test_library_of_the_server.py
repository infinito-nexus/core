# covers: roles/svc-db-openldap/tasks/*.yml library/ldap_*.py
"""The roles that search the directory on the server find its library there in every form."""

from __future__ import annotations

import ast
import unittest
from typing import TYPE_CHECKING

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

if TYPE_CHECKING:
    from collections.abc import Iterator

TASKS = PROJECT_ROOT / "roles" / "svc-db-openldap" / "tasks"


def _installs(name: str, above: tuple[str, ...] = ()) -> Iterator[tuple[str, tuple]]:
    """
    Args:
        name: a task file of the role.
        above: the conditions this file runs under.

    Returns:
        Each Python package the file and those it runs install on the server, with
        all conditions on the way there.
    """
    for task in load_yaml_any(str(TASKS / name)):
        when = task.get("when", [])
        conditions = (*above, *(when if isinstance(when, list) else [str(when)]))
        included = TASKS / str(task.get("include_tasks"))
        if included.is_file():
            yield from _installs(str(included.relative_to(TASKS)), conditions)
        elif task.get("include_role", {}).get("name") == "sys-pip-install":
            yield task["vars"]["package_name"], conditions


def _asked_for() -> set[str]:
    """
    Returns:
        The packages that the modules for the directory name when one is missing.
    """
    return {
        call.args[0].value
        for path in (PROJECT_ROOT / "library").glob("ldap_*.py")
        for call in ast.walk(ast.parse(read_text(str(path))))
        if isinstance(call, ast.Call)
        and getattr(call.func, "id", None) == "missing_required_lib"
    }


class TestLibraryOfTheServer(unittest.TestCase):
    def test_every_form_installs_the_library(self) -> None:
        asked_for = _asked_for()
        self.assertTrue(asked_for)
        for clustered in (True, False):
            with self.subTest(clustered=clustered):
                deploy = Templar(
                    loader=DataLoader(), variables={"OPENLDAP_HA": clustered}
                )
                installed = {
                    package
                    for package, conditions in _installs("00_core.yml")
                    if all(
                        deploy.evaluate_conditional(trust_as_template(condition))
                        for condition in conditions
                    )
                }
                self.assertEqual(asked_for, installed)


if __name__ == "__main__":
    unittest.main()
