from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import (
    ROLE_FILE_META_VARIANTS,
    ROLE_FILE_README,
    ROLE_FILE_TEMPL_COMPOSE,
)

ROLE = PROJECT_ROOT / "roles" / "web-app-proxmox"
DOCKERFILE = read_text(str(ROLE / "templates" / "Dockerfile.j2"))
COMPOSE = read_text(str(ROLE / ROLE_FILE_TEMPL_COMPOSE))
README = read_text(str(ROLE / ROLE_FILE_README))
TASK_LIST = load_yaml_any(str(ROLE / "tasks" / "00_core.yml"), default_if_missing=[])
GUARD = load_yaml_any(
    str(ROLE / "tasks" / "utils" / "stack" / "guard.yml"), default_if_missing=[]
)
VARIANTS = load_yaml_any(str(ROLE / ROLE_FILE_META_VARIANTS), default_if_missing=[])


def _include(target: str) -> dict:
    for task in TASK_LIST:
        if target in str(task.get("ansible.builtin.include_tasks", "")):
            return task
    raise AssertionError(f"00_core.yml does not include {target}")


def _list_after(key: str) -> list[str]:
    block = re.search(rf"^\s*{key}:\n((?:\s+- .+\n)+)", COMPOSE, re.MULTILINE)
    return [line.strip()[2:] for line in block.group(1).splitlines()] if block else []


def _readme_section(title: str) -> str:
    match = re.search(
        rf"^## {title}\n(.*?)(?=^## |\Z)", README, re.MULTILINE | re.DOTALL
    )
    return match.group(1) if match else ""


class TestImage(unittest.TestCase):
    def test_every_build_argument_is_passed(self):
        args = re.findall(r"^ARG (\w+)$", DOCKERFILE, re.MULTILINE)
        self.assertTrue(args)
        for arg in args:
            self.assertIn(f"{arg}:", COMPOSE, arg)


class TestGrants(unittest.TestCase):
    def test_every_device_and_capability_has_a_reason(self):
        reasons = _readme_section("Devices, capabilities and namespaces")
        grants = _list_after("devices") + _list_after("cap_add")
        self.assertTrue(grants)
        for grant in grants:
            self.assertRegex(reasons, rf"\*\*`{re.escape(grant)}`:\*\* \S", grant)


class TestGates(unittest.TestCase):
    def test_gates_are_the_stack_guard_and_not_the_role_flow(self):
        gates = {task["name"] for task in GUARD if "ansible.builtin.assert" in task}
        self.assertTrue(gates)
        names = {task.get("name", "") for task in TASK_LIST}
        self.assertEqual(gates & names, set())

    def test_no_variant_requests_the_onion(self):
        for variant in VARIANTS:
            self.assertNotIn("tor", variant["services"])


class TestHostChecks(unittest.TestCase):
    def test_a_redeploy_counts_its_agent_vms_as_free(self):
        names = [task.get("name", "") for task in TASK_LIST]
        read = TASK_LIST[
            names.index(
                "🔍 Read what the running Proxmox VE of {{ application_id }} already holds"
            )
        ]
        count = TASK_LIST[
            names.index(
                "🧮 Count what the agent VMs of {{ application_id }} hold as free for a redeploy"
            )
        ]
        check = _include("svc-ai-agent-broker/tasks/utils/vm/capacity.yml")
        self.assertLess(TASK_LIST.index(read), TASK_LIST.index(count))
        self.assertLess(TASK_LIST.index(count), TASK_LIST.index(check))


class TestLogin(unittest.TestCase):
    def test_access_follows_the_stack_and_the_sync_follows_access(self):
        names = [task.get("name", "") for task in TASK_LIST]
        access = names.index(_include("01_access.yml")["name"])
        sync_task = _include("tasks/utils/rbac/sync.yml")
        self.assertGreater(
            access, names.index("🚿 Flush compose for {{ application_id }}")
        )
        self.assertGreater(names.index(sync_task["name"]), access)


if __name__ == "__main__":
    unittest.main()
