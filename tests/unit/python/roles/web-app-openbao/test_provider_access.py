from __future__ import annotations

import unittest
from typing import TYPE_CHECKING, Any

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from pathlib import Path

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"
SHARED = "provision-shared"


def task_of(path: Path, register: str) -> dict[str, Any]:
    return next(
        task for task in load_yaml_any(str(path)) if task.get("register") == register
    )


class TestTheSharedPolicyRetirement(unittest.TestCase):
    def test_the_deploy_runs_it_after_the_workspace_policies(self) -> None:
        path = ROLE_DIR / "tasks/07_workspaces.yml"
        registers = [task.get("register") for task in load_yaml_any(str(path))]
        self.assertLess(
            registers.index("openbao_tenancy_policy"),
            registers.index("openbao_shared_provision_drop"),
        )
        task = task_of(path, "openbao_shared_provision_drop")
        stdin = "{{ lookup('file', 'shell/drop-shared-provision.sh') }}"
        self.assertEqual(task["args"]["stdin"], stdin)
        self.assertIn(
            "sh -s -- {{ OPENBAO_JWT_MOUNT | quote }}", task["ansible.builtin.shell"]
        )

    def test_no_template_or_policy_list_brings_the_shared_policy_back(self) -> None:
        variables = load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))
        self.assertNotIn(SHARED, variables["OPENBAO_TENANCY_POLICIES"])
        self.assertFalse(
            (ROLE_DIR / "templates/policies" / f"{SHARED}.hcl.j2").exists()
        )


class TestThePruneWiring(unittest.TestCase):
    def test_apply_keeps_the_table_and_destroy_keeps_no_provider(self) -> None:
        tasks = ROLE_DIR / "tasks/workspace"
        apply = task_of(tasks / "apply.yml", "openbao_workspace_provider_prune")
        destroy = task_of(
            tasks / "destroy.yml", "openbao_workspace_provider_role_delete"
        )
        stdin = "{{ lookup('file', 'shell/prune-provider-access.sh') }}"
        for task in (apply, destroy):
            with self.subTest(task=task["name"]):
                self.assertEqual(task["args"]["stdin"], stdin)
        variables = load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))
        self.assertEqual(
            variables["OPENBAO_PROVISION_PROVIDER_NAMES"],
            "{{ OPENBAO_PROVISION_SECRETS | list }}",
        )
        table = "{{ OPENBAO_PROVISION_PROVIDER_NAMES | map('quote') | join(' ') }}"
        workspace = "ws-{{ WORKSPACE }}"
        applied = apply["ansible.builtin.shell"].rstrip()
        self.assertTrue(applied.endswith(f"{workspace} {table}"))
        self.assertTrue(destroy["ansible.builtin.shell"].rstrip().endswith(workspace))


if __name__ == "__main__":
    unittest.main()
