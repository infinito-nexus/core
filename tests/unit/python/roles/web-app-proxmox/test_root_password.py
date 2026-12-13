from __future__ import annotations

import re
import unittest

from tests.utils.ansible_assert import assert_task, evaluate, holds, message
from utils.cache.yaml import load_yaml_any

from ._render import DOCKERFILE, ROLE, planted, render

VM_FLAVOR = ROLE / "tasks" / "flavors" / "vm.yml"
GUEST_FILE = "flavors/vm/guest.yml"
GUEST_INCLUDE = next(
    task
    for task in load_yaml_any(str(VM_FLAVOR), default_if_missing=[])
    if "ansible.builtin.include_tasks" in task
)
GUEST_TASKS = load_yaml_any(str(ROLE / "tasks" / GUEST_FILE), default_if_missing=[])
LOCKED_ASSERT = "🛑 Refuse a Proxmox VE guest whose root password is not locked"
GUEST_LOCK = "pve-guest usermod -L root"
LOCKED = "root L 2026-11-23 0 99999 7 -1"
USABLE = "root P 2026-11-23 0 99999 7 -1"
EMPTY = "root NP 2026-11-23 0 99999 7 -1"
PASSWORD_WRITE = re.compile(r"\busermod\b.*\s-[pU]\b|\bchpasswd\b|\bpasswd\b")
IMAGE_LOCK = " && usermod -L root \\"
IMAGE_INSTALL = "install -y --no-install-recommends ${PROXMOX_PACKAGES} systemd-sysv"


def image_findings(dockerfile: str) -> list[str]:
    """Args:
        dockerfile: the Dockerfile rendered for the container flavor.

    Returns:
        Every way the image leaves root@pam with a password it does not lock.
    """
    lines = dockerfile.splitlines()
    install = next((n for n, line in enumerate(lines) if IMAGE_INSTALL in line), -1)
    if install < 0:
        return ["the image installs no Proxmox VE"]
    if IMAGE_LOCK not in lines[install + 1 :]:
        return ["the image never locks the root password after the install"]
    return [
        f"{line.strip()!r} writes the root password"
        for line in lines
        if PASSWORD_WRITE.search(line)
    ]


def _cmd(task: dict) -> str:
    return str((task.get("ansible.builtin.shell") or {}).get("cmd", ""))


def _lock_task(tasks: list[dict]) -> dict:
    return next(task for task in tasks if GUEST_LOCK in _cmd(task))


class TestDeployLock(unittest.TestCase):
    def test_the_lock_runs_only_while_root_keeps_a_usable_password(self):
        when = _lock_task(GUEST_TASKS)["when"]
        for stdout, runs in ((USABLE, True), (EMPTY, True), (LOCKED, False)):
            scope = {"proxmox_guest_root_status": {"stdout": stdout}}
            self.assertIs(bool(evaluate(when, scope)), runs, stdout)

    def test_the_lock_skips_a_node_that_does_not_host_the_stack(self):
        self.assertEqual(GUEST_INCLUDE["ansible.builtin.include_tasks"], GUEST_FILE)
        when = GUEST_INCLUDE["when"]
        self.assertIs(bool(evaluate(when, {"IS_STACK_HOST": False})), False)
        self.assertIs(bool(evaluate(when, {"IS_STACK_HOST": True})), True)

    def test_the_deploy_refuses_a_guest_whose_root_stays_unlocked(self):
        check = assert_task(ROLE / "tasks" / GUEST_FILE, LOCKED_ASSERT)
        self.assertTrue(holds(check, {"proxmox_guest_root_locked": {"stdout": LOCKED}}))
        for stdout in (USABLE, EMPTY, ""):
            scope = {
                "application_id": "web-app-proxmox",
                "proxmox_guest_root_locked": {"stdout": stdout},
            }
            self.assertFalse(holds(check, scope), stdout)
            self.assertIn(stdout, message(check, scope))


class TestContainerRoot(unittest.TestCase):
    def test_the_container_image_locks_root(self):
        self.assertEqual(image_findings(render(DOCKERFILE, "container")), [])

    def test_negative_control_an_image_without_the_lock_is_caught(self):
        mutant = planted(DOCKERFILE, f"{IMAGE_LOCK}\n", "")
        self.assertEqual(
            image_findings(render(mutant, "container")),
            ["the image never locks the root password after the install"],
        )


if __name__ == "__main__":
    unittest.main()
