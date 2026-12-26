from __future__ import annotations

import unittest

from ansible.plugins.filter.core import FilterModule
from ansible.plugins.test.core import TestModule
from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

EMAIL = PROJECT_ROOT / "roles/web-app-keycloak/tasks/update/06_users/email"
SELECTIONS = ("federated.yml", "verified.yml")
SUMMARY = "summary updated=1 unchanged=0 none=0 missing=0 foreign=0 refused=1 failed=0"


def rendered(env: NativeEnvironment, expressions: dict, given: dict) -> dict:
    """
    Args:
        env: the environment with Ansible's filters.
        expressions: the ``vars`` of a task.
        given: the variables the task sees.
    """
    return {
        name: env.from_string(value).render(**given)
        for name, value in expressions.items()
    }


def refusal_report(selection: str, lines: list[str]) -> str | None:
    """
    Args:
        selection: the task file that runs email_verified.py.
        lines: the lines the script printed.

    Returns:
        The message that names refused users, or None when the step is skipped.
    """
    env = NativeEnvironment(undefined=StrictUndefined)
    env.filters.update(FilterModule().filters())
    env.tests.update(TestModule().tests())
    tasks = load_yaml_any(str(EMAIL / selection))
    register = next(
        task["vars"]["rest_script_register"]
        for task in tasks
        if "rest_script_register" in task.get("vars", {})
    )
    include = next(
        task
        for task in tasks
        if str(task.get("ansible.builtin.include_tasks")).endswith("/refused.yml")
    )
    given = rendered(env, include["vars"], {register: {"stdout_lines": lines}})
    (report,) = load_yaml_any(str(EMAIL / "refused.yml"))
    given |= rendered(env, report["vars"], given)
    if not env.compile_expression(report["when"])(**given):
        return None
    return env.from_string(report["ansible.builtin.debug"]["msg"]).render(**given)


class TestRefusalReport(unittest.TestCase):
    def test_every_refused_user_is_named_with_its_fields_and_nobody_else(self):
        lines = ["refused biber: email, phoneNumber", "updated castor", SUMMARY]
        for selection in SELECTIONS:
            with self.subTest(selection=selection):
                report = refusal_report(selection, lines)
                self.assertIn("biber: email, phoneNumber", report)
                self.assertNotIn("castor", report)

    def test_a_run_without_refusals_reports_nothing(self):
        for selection in SELECTIONS:
            with self.subTest(selection=selection):
                self.assertIsNone(refusal_report(selection, ["updated castor"]))


if __name__ == "__main__":
    unittest.main()
