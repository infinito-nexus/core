from __future__ import annotations

import re
import unittest
from pathlib import PurePath

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text
from utils.tests.layout import is_test_path

HOST_SOCKET = re.compile(r"docker\.sock|/var/run/docker\b")
LOCAL_STACK = ("compose.yml", "compose/")
ROLE_SUFFIXES = (".py", ".sh", ".j2")
CUSTOM_ROLE = "web-app-cst-"
ROLE_REMOVAL = re.compile(
    r"(?m)^(?![ \t]*#)[^\n]*?"
    r'(?:compose_cmd\(\s*"down"|\b(?:system|container) prune\b|\bcompose\b[^#\n]*\bdown\b)'
)
E2E_CLI = "/tests/e2e/cli/"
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
        and (not is_test_path(rel) or E2E_CLI in rel)
        and not rel.split("/")[1].startswith(CUSTOM_ROLE)
        and ROLE_REMOVAL.search(read_text(path))
    }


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
