from __future__ import annotations

import re
import unittest
from pathlib import PurePath

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text

HOST_SOCKET = re.compile(r"docker\.sock|/var/run/docker\b")
LOCAL_STACK = ("compose.yml", "compose/")
UNIT_NAMES = PROJECT_ROOT / "group_vars" / "all" / "06_daemons.yml"
UNIT_NAME = re.compile(r"(?m)^(\w+):\s*\"\{\{\s*lookup\('unit_name',\s*'([\w-]+)'")
TIMER_ON = re.compile(r"(?m)^\s*system_service_timer_enabled:\s*true\b")
HOST_TIMER_REMOVERS = {
    "svc-bkp-volume-2-local",
    "sys-ctl-cln-docker",
    "sys-ctl-rpr-container-soft",
}
ROLE_SUFFIXES = (".py", ".sh", ".j2")
CUSTOM_ROLE = "web-app-cst-"
ROLE_REMOVAL = re.compile(
    r"(?m)^(?![ \t]*#)[^\n]*?"
    r'(?:compose_cmd\(\s*"down"|\b(?:system|container) prune\b|\bcompose\b[^#\n]*\bdown\b)'
)
ROLE_REMOVERS = {
    "svc-bkp-volume-2-local",
    "sys-ctl-cln-docker",
    "sys-ctl-rpr-container-soft",
    "sys-svc-compose",
}


def _relative(path: str) -> str:
    return PurePath(path).relative_to(PROJECT_ROOT).as_posix()


def _local_stack_files() -> dict[str, str]:
    return {
        rel: read_text(path)
        for path in iter_project_files()
        if (rel := _relative(path)).startswith(LOCAL_STACK)
    }


def _role_removers() -> set[str]:
    return {
        rel.split("/")[1]
        for path in iter_project_files(extensions=ROLE_SUFFIXES)
        if (rel := _relative(path)).startswith("roles/")
        and not rel.split("/")[1].startswith(CUSTOM_ROLE)
        and ROLE_REMOVAL.search(read_text(path))
    }


def _role_tasks() -> dict[str, str]:
    tasks: dict[str, list[str]] = {}
    for path in iter_project_files(extensions=(".yml",)):
        parts = _relative(path).split("/")
        if parts[0] == "roles" and len(parts) > 3 and parts[2] == "tasks":
            tasks.setdefault(parts[1], []).append(read_text(path))
    return {role: "\n".join(texts) for role, texts in tasks.items()}


def _host_unattended_roles() -> set[str]:
    tasks = _role_tasks()
    timers = {role for role, text in tasks.items() if TIMER_ON.search(text)}
    units = dict(UNIT_NAME.findall(read_text(str(UNIT_NAMES))))
    triggered = {
        role
        for name, role in units.items()
        if any(re.search(rf"\b{name}\b", tasks.get(timer, "")) for timer in timers)
    }
    return timers | triggered


class TestDeployStackLifecycle(unittest.TestCase):
    def test_the_role_installed_host_timers_that_remove_stacks_are_pinned(  # nocheck: test.text-presence -- repository-wide scan of every role's tasks and scripts for stack-removing timers
        self,
    ) -> None:
        self.assertEqual(ROLE_REMOVERS & _host_unattended_roles(), HOST_TIMER_REMOVERS)


class TestNoHostDockerSocket(unittest.TestCase):
    def test_no_local_stack_mounts_the_host_docker_socket(self) -> None:
        self.assertEqual(
            [
                rel
                for rel, text in _local_stack_files().items()
                if HOST_SOCKET.search(text)
            ],
            [],
        )
        self.assertTrue(
            HOST_SOCKET.search("- /var/run/docker.sock:/var/run/docker.sock\n")
        )


class TestRoleRemovers(unittest.TestCase):
    def test_the_role_scripts_that_remove_projects_or_containers_are_pinned(
        self,
    ) -> None:
        self.assertEqual(_role_removers(), ROLE_REMOVERS)
        self.assertTrue(ROLE_REMOVAL.search('compose_cmd("down", path, name)'))
        self.assertIsNone(ROLE_REMOVAL.search("# tearing a compose stack down races\n"))


if __name__ == "__main__":
    unittest.main()
