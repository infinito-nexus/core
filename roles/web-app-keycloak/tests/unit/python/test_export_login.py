from __future__ import annotations

import copy
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE_DIR = PROJECT_ROOT / "roles/web-app-keycloak"
LOGIN_TASKS = ROLE_DIR / "tasks/utils/export_login.yml"
GATES = [
    "KEYCLOAK_ORGANIZATIONS_ENABLED | bool",
    "(groups.get('web-app-openbao') or []) | length > 0",
]
LOGIN = "KEYCLOAK_EXPORT_CLIENT_LOGIN"


def login_findings(task: dict) -> list[str]:
    """
    Args:
        task: the task that hands the export client's login to OpenBao.

    Returns:
        What keeps it from writing that login through the OpenBao key helper,
        only while organizations and an OpenBao host exist.
    """
    findings = []
    if task.get("ansible.builtin.include_role") != {
        "name": "web-app-openbao",
        "tasks_from": "utils/kv_handoff.yml",
    }:
        findings.append(f"include is {task.get('ansible.builtin.include_role')}")
    wanted = {
        "openbao_kv_state": "present",
        "openbao_kv_mount": f"{{{{ {LOGIN}.mount }}}}",
        "openbao_kv_path": f"{{{{ {LOGIN}.path }}}}",
        "openbao_kv_data": f"{{{{ {LOGIN}.data }}}}",
    }
    findings.extend(
        f"{name} is {task.get('vars', {}).get(name)!r}"
        for name, value in wanted.items()
        if task.get("vars", {}).get(name) != value
    )
    if task.get("when") != GATES:
        findings.append(f"when is {task.get('when')!r}")
    return findings


class TestExportLogin(unittest.TestCase):
    def test_the_login_is_written_through_the_key_helper_behind_both_gates(
        self,
    ) -> None:
        (task,) = load_yaml_any(str(LOGIN_TASKS))
        self.assertEqual(login_findings(task), [])

    def test_the_check_catches_a_dropped_gate_or_a_foreign_path(self) -> None:
        (task,) = load_yaml_any(str(LOGIN_TASKS))
        for name, change in (
            ("no organizations gate", lambda t: t["when"].pop(0)),
            ("no openbao gate", lambda t: t["when"].pop(1)),
            ("foreign path", lambda t: t["vars"].update(openbao_kv_path="export/x")),
            ("absent", lambda t: t["vars"].update(openbao_kv_state="absent")),
        ):
            with self.subTest(change=name):
                planted = copy.deepcopy(task)
                change(planted)
                self.assertTrue(login_findings(planted))


if __name__ == "__main__":
    unittest.main()
