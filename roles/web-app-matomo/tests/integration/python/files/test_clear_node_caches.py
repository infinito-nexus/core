import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-matomo/files/shell/clear_node_caches.sh"

FAKE_CONTAINER = """#!/bin/sh
case "$1" in
    ps) case "$*" in *"service.name=stack_matomo "*) printf '%s' "$FAKE_TASKS" ;; esac ;;
    exec) printf '%s\\n' "$*" >> "$FAKE_LOG"; [ "$4" != broken ] ;;
esac
"""


def clear(service: str, *tasks: str) -> tuple[int, list[str]]:
    """
    Args:
        service: name of the swarm service to clear.
        tasks: ids of the containers that run stack_matomo on the node.

    Returns:
        The exit code and the ``container exec`` calls of the script.
    """
    with tempfile.TemporaryDirectory() as tmp:
        fake = Path(tmp, "container")
        fake.write_text(FAKE_CONTAINER, encoding="utf-8")
        fake.chmod(0o755)
        log = Path(tmp, "log")
        log.touch()
        env = {
            **os.environ,
            "PATH": f"{tmp}:{os.environ['PATH']}",
            "FAKE_TASKS": "".join(f"{task}\n" for task in tasks),
            "FAKE_LOG": str(log),
        }
        code = subprocess.run(
            ["sh", str(SCRIPT), service, "www-data", "/html/console"],
            env=env,
            capture_output=True,
            check=False,
        ).returncode
        calls = log.read_text()  # nocheck: cache-read tempdir log the script writes
        return code, calls.splitlines()


class TestClearNodeCaches(unittest.TestCase):
    def test_every_replica_on_the_node_is_cleared(self):
        code, calls = clear("stack_matomo", "aaa", "bbb")
        self.assertEqual(code, 0)
        self.assertEqual(
            calls,
            [
                f"exec --user www-data {task} php /html/console core:clear-caches --no-ansi"
                for task in ("aaa", "bbb")
            ],
        )

    def test_a_node_without_a_replica_fails(self):
        code, calls = clear("stack_other", "aaa")
        self.assertNotEqual(code, 0)
        self.assertEqual(calls, [])

    def test_a_failing_console_fails_the_script(self):
        code, _ = clear("stack_matomo", "broken", "bbb")
        self.assertNotEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
