from __future__ import annotations

import re
import unittest
from typing import Any

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"
TOKEN_ROLE = {
    "allowed_policies": "$p",
    "disallowed_policies": "default",
    "orphan": "false",
    "renewable": "false",
    "token_explicit_max_ttl": "{{ OPENBAO_JWT_TOKEN_TTL.provision }}",
    "token_no_default_policy": "true",
}


def destroy_tasks() -> list[dict[str, Any]]:
    return load_yaml_any(str(ROLE_DIR / "tasks/workspace/destroy.yml"))


def apply_task(register: str) -> dict[str, Any]:
    tasks = load_yaml_any(str(ROLE_DIR / "tasks/workspace/apply.yml"))
    return next(task for task in tasks if task.get("register") == register)


def child_task_shell() -> str:
    return apply_task("openbao_workspace_child_policy")["ansible.builtin.shell"]


def token_role_findings(shell: str) -> list[str]:
    """
    Args:
        shell: the command of the apply task that writes the transit policy and
            the DNS broker caller policy.

    Returns:
        A missing write of the token role ``$p-child`` of that policy, and each
        field of it that differs from ``TOKEN_ROLE`` or that it adds.
    """
    if "r=auth/token/roles/$p-child;" not in shell:
        return ["no token role $p-child"]
    written = shell.split("bao write $r ", 1)[1].split(" >/dev/null", 1)[0]
    fields = dict(re.findall(r"(\w+)=(\{\{ [^}]+ \}\}|\S+)", written))
    differing = [
        f"{key}={fields.get(key)}"
        for key, value in TOKEN_ROLE.items()
        if fields.get(key) != value
    ]
    return differing + [f"{key} added" for key in fields if key not in TOKEN_ROLE]


class TestTheDestroyOrder(unittest.TestCase):
    def test_the_key_goes_after_the_roles_and_the_secrets(self) -> None:
        registers = [task.get("register") for task in destroy_tasks()]
        key = registers.index("openbao_workspace_key_delete")
        self.assertLess(registers.index("openbao_workspace_role_delete"), key)
        self.assertLess(registers.index("openbao_workspace_erase"), key)

    def test_destroy_drops_the_platform_records_apply_pins_after_the_key(
        self,
    ) -> None:
        registers = [task.get("register") for task in destroy_tasks()]
        self.assertEqual(registers.count("openbao_workspace_record_delete"), 1)
        self.assertLess(
            registers.index("openbao_workspace_key_delete"),
            registers.index("openbao_workspace_record_delete"),
        )

    def test_the_key_goes_after_the_provider_roles(self) -> None:
        registers = [task.get("register") for task in destroy_tasks()]
        self.assertLess(
            registers.index("openbao_workspace_provider_role_delete"),
            registers.index("openbao_workspace_key_delete"),
        )

    def test_apply_writes_the_token_roles_that_alone_mint_each_child(self) -> None:
        task = apply_task("openbao_workspace_child_policy")
        self.assertEqual(
            [(item["suffix"], item["policy"]) for item in task["loop"]],
            [
                ("transit", "workspace/transit_policy.hcl.j2"),
                ("dns", "workspace/dns_policy.hcl.j2"),
            ],
        )
        self.assertEqual(token_role_findings(task["ansible.builtin.shell"]), [])

    def test_control_a_child_role_that_keeps_default_is_found(self) -> None:
        shell = child_task_shell()
        planted = shell.replace(
            "token_no_default_policy=true", "token_no_default_policy=false"
        )
        self.assertNotEqual(planted, shell)
        self.assertEqual(
            token_role_findings(planted), ["token_no_default_policy=false"]
        )

    def test_control_a_renewable_token_role_is_found(self) -> None:
        shell = child_task_shell()
        planted = shell.replace("renewable=false", "renewable=true")
        self.assertNotEqual(planted, shell)
        self.assertEqual(token_role_findings(planted), ["renewable=true"])


if __name__ == "__main__":
    unittest.main()
