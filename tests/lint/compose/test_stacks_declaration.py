from __future__ import annotations

import re
import unittest
from pathlib import PurePath

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text

HOST_SOCKET = re.compile(r"docker\.sock|/var/run/docker\b")
LOCAL_STACK = ("compose.yml", "compose/")


def _relative(path: str) -> str:
    return PurePath(path).relative_to(PROJECT_ROOT).as_posix()


def _local_stack_files() -> dict[str, str]:
    return {
        rel: read_text(path)
        for path in iter_project_files()
        if (rel := _relative(path)).startswith(LOCAL_STACK)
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


if __name__ == "__main__":
    unittest.main()
