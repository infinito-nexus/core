from __future__ import annotations

import importlib
import re
import unittest
from typing import Any

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

_unit = importlib.import_module(
    "roles.web-app-openbao.tests.unit.python.policies._task_includes"
)
role_task_files = _unit.role_task_files
role_stages = _unit.role_stages
_tasks = _unit._tasks
included_file = _unit.included_file
names_target = _unit.names_target
STAGE_FILE = _unit.STAGE_FILE
TASKS_DIR = _unit.TASKS_DIR
WRITER = _unit.WRITER

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"
RUNTIME_GATE = re.compile(r"RUNTIME in \[[^\]]*\]")
LOOPS = ("loop", "with_items")
PLAYWRIGHT_VAR = "OPENBAO_PLAYWRIGHT_APPROLE"
WRITE_GATE = "OPENBAO_PLAYWRIGHT_ENABLED | bool"
WITHDRAW_GATE = "not (OPENBAO_PLAYWRIGHT_ENABLED | bool)"
POLICY_REFERENCE = re.compile(
    rf"playwright\.hcl\.j2|{PLAYWRIGHT_VAR}\s*~\s*['\"]\.hcl\.j2['\"]"
)
POLICY_DELETE = "bao policy delete"
PLANTED_POLICY = f"{{{{ {PLAYWRIGHT_VAR} }}}}"


def role_vars() -> dict[str, Any]:
    return load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))


def playwright_config() -> dict:
    services = load_yaml_any(str(ROLE_DIR / ROLE_FILE_META_SERVICES))
    return services["openbao"]["workspaces"]["playwright"]


def runtimes_of(text: str) -> set[str]:
    """
    Args:
        text: a task file or an expression with a test-runtime gate.

    Returns:
        The ``RUNTIME in [...]`` conditions it names.

    Raises:
        ValueError: it names none, so two such texts would seem to agree.
    """
    found = set(RUNTIME_GATE.findall(text))
    if not found:
        raise ValueError("no `RUNTIME in [...]` condition")
    return found


def literal_vars() -> dict[str, Any]:
    return {
        key: value
        for key, value in role_vars().items()
        if isinstance(value, str) and "{{" not in value
    }


def _listed(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def gate_findings(stage: list[dict]) -> list[str]:
    """
    Args:
        stage: the parsed ``tasks/08_playwright.yml``.

    Returns:
        One message when the writer of the policy is included without the
        test-runtime gate, and one when no task outside that gate deletes the
        policy.
    """
    includes = [
        task
        for task in stage
        if (written := included_file(task)) is not None
        and names_target(written, WRITER)
    ]
    findings = (
        []
        if includes and all(task.get("when") == WRITE_GATE for task in includes)
        else [f"{WRITER} is included without {WRITE_GATE}"]
    )
    if not any(
        task.get("when") == WITHDRAW_GATE
        and any(POLICY_DELETE in str(step) for step in task["block"])
        for task in stage
        if "block" in task
    ):
        findings.append(
            "no task deletes the playwright policy outside the test runtimes"
        )
    return findings


def policy_writers(files: dict[str, str]) -> set[str]:
    """
    Args:
        files: see ``role_task_files``.

    Returns:
        Every task file that names the playwright policy template, by its
        basename or as ``'policies/' ~ OPENBAO_PLAYWRIGHT_APPROLE ~ '.hcl.j2'``.
    """
    return {path for path, text in files.items() if POLICY_REFERENCE.search(text)}


def policy_lists(values: dict[str, Any], stages: dict[str, Any]) -> list[str]:
    """
    Args:
        values: the role vars.
        stages: see ``role_stages``.

    Returns:
        Every list var with an item that names the playwright policy, by its
        value or through ``OPENBAO_PLAYWRIGHT_APPROLE``, and one entry per task
        whose ``loop`` or ``with_items`` names it.
    """
    name = values[PLAYWRIGHT_VAR]
    found = [
        key
        for key, value in values.items()
        if isinstance(value, list)
        and any(item == name or PLAYWRIGHT_VAR in str(item) for item in value)
    ]
    found.extend(
        f"{path} loops over {PLAYWRIGHT_VAR}"
        for path, tasks in stages.items()
        for task, _ in _tasks(tasks, ())
        for key in LOOPS
        if key in task
        and (PLAYWRIGHT_VAR in str(task[key]) or name in _listed(task[key]))
    )
    return sorted(found)


class TestThePlaywrightLogins(unittest.TestCase):
    def test_the_logins_live_on_the_platform_mount(self) -> None:
        self.assertEqual(
            playwright_config()["mount"], literal_vars()["OPENBAO_PLATFORM_MOUNT"]
        )

    def test_the_deploy_seeds_every_configured_login(self) -> None:
        self.assertEqual(
            set(role_vars()["OPENBAO_PLAYWRIGHT_LOGINS"]),
            set(playwright_config()["logins"]),
        )

    def test_the_approle_follows_the_runtimes_of_the_test_runner(self) -> None:
        self.assertEqual(
            runtimes_of(role_vars()["OPENBAO_PLAYWRIGHT_ENABLED"]),
            runtimes_of(read_text(str(PROJECT_ROOT / "tasks/stages/02_server.yml"))),
        )

    def test_a_gate_without_runtimes_agrees_with_nothing(self) -> None:
        with self.assertRaises(ValueError):
            runtimes_of("{{ RUNTIME == 'dev' }}")


class TestTheTokenLookupGrant(unittest.TestCase):
    def test_only_the_gated_writer_renders_the_policy(self) -> None:
        self.assertEqual(policy_writers(role_task_files()), {WRITER})
        self.assertEqual(policy_lists(role_vars(), role_stages()), [])
        self.assertEqual(gate_findings(load_yaml_any(str(TASKS_DIR / STAGE_FILE))), [])

    def test_negative_control_an_ungated_writer_is_caught(self) -> None:
        stage = [
            {key: value for key, value in task.items() if key != "when"}
            if included_file(task) is not None
            else task
            for task in load_yaml_any(str(TASKS_DIR / STAGE_FILE))
        ]
        self.assertEqual(
            gate_findings(stage), [f"{WRITER} is included without {WRITE_GATE}"]
        )

    def test_negative_control_a_stage_that_keeps_the_policy_is_caught(
        self,
    ) -> None:
        stage = [
            task
            for task in load_yaml_any(str(TASKS_DIR / STAGE_FILE))
            if task.get("when") != WITHDRAW_GATE
        ]
        self.assertEqual(
            gate_findings(stage),
            ["no task deletes the playwright policy outside the test runtimes"],
        )

    def test_negative_control_a_basename_reference_is_caught(self) -> None:
        files = {
            **role_task_files(),
            "planted.yml": '- ansible.builtin.template:\n    src: "playwright.hcl.j2"\n',
        }
        self.assertEqual(policy_writers(files), {WRITER, "planted.yml"})

    def test_negative_control_a_dynamic_reference_is_caught(self) -> None:
        files = {
            **role_task_files(),
            "planted.yml": (
                "- ansible.builtin.shell: bao policy write - \n"
                "  args:\n"
                "    stdin: \"{{ lookup('template', 'policies/' ~ "
                f"{PLAYWRIGHT_VAR} ~ '.hcl.j2') }}}}\"\n"
            ),
        }
        self.assertEqual(policy_writers(files), {WRITER, "planted.yml"})

    def test_negative_control_a_policy_list_that_names_playwright_is_caught(
        self,
    ) -> None:
        values = role_vars()
        for item in (values[PLAYWRIGHT_VAR], PLANTED_POLICY):
            with self.subTest(item=item):
                planted_values = {
                    **values,
                    "OPENBAO_TENANCY_POLICIES": [
                        *values["OPENBAO_TENANCY_POLICIES"],
                        item,
                    ],
                }
                self.assertEqual(
                    policy_lists(planted_values, role_stages()),
                    ["OPENBAO_TENANCY_POLICIES"],
                )

    def test_negative_control_a_loop_that_names_playwright_is_caught(self) -> None:
        stages = {
            **role_stages(),
            "planted.yml": [{"name": "planted", "loop": ["tenant", PLANTED_POLICY]}],
        }
        self.assertEqual(
            policy_lists(role_vars(), stages),
            [f"planted.yml loops over {PLAYWRIGHT_VAR}"],
        )


if __name__ == "__main__":
    unittest.main()
