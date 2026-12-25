from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import (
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


def _lists_after(key: str, text: str) -> list[str]:
    blocks = re.findall(rf"^\s*{key}:\n((?:\s+- .+\n)+)", text, re.MULTILINE)
    return [line.strip()[2:] for block in blocks for line in block.splitlines()]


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
        grants = _lists_after("devices", COMPOSE) + _lists_after("cap_add", COMPOSE)
        self.assertTrue(grants)
        for grant in grants:
            self.assertRegex(reasons, rf"\*\*`{re.escape(grant)}`:\*\* \S", grant)

    def test_the_list_of_every_branch_counts(self):
        text = (
            "{% if vm %}\n"
            "    devices:\n"
            "      - /dev/kvm\n"
            "{% else %}\n"
            "    devices:\n"
            "      - /dev/fuse\n"
            "{% endif %}\n"
        )
        self.assertEqual(_lists_after("devices", text), ["/dev/kvm", "/dev/fuse"])


class TestGates(unittest.TestCase):
    def test_gates_are_the_stack_guard_and_not_the_role_flow(self):
        gates = {task["name"] for task in GUARD if "ansible.builtin.assert" in task}
        self.assertTrue(gates)
        names = {task.get("name", "") for task in TASK_LIST}
        self.assertEqual(gates & names, set())


if __name__ == "__main__":
    unittest.main()
