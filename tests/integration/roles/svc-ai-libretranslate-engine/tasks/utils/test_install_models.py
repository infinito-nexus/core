from __future__ import annotations

import http.server
import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

unit = importlib.import_module(
    "tests.unit.python.roles.svc-ai-libretranslate-engine.tasks.utils.test_install_models"
)
WAIT = unit.WAIT
_render = unit._render
_tasks = unit._tasks

HEALTH = (
    PROJECT_ROOT / "roles/svc-ai-libretranslate-engine/files/python/health_ready.py"
)
FIXTURES = Path(__file__).with_name("fixtures")
FAKE_CONTAINER = FIXTURES / "exec_passthrough_container_stub.sh"
RESTARTING = (
    "Error response from daemon: Container "
    "19e44fa354e545a1007b37cfee53f6e064b8c5cbc9ca57a6b2cc09503874ba16"
    " is restarting, wait until the container is running"
)
FAKE_RESTARTING = FIXTURES / "restarting_container_stub.sh"
FAKE_KILLED = FIXTURES / "killed_container_stub.sh"
DEAD_PROXY = "http://127.0.0.1:9"


class _Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(self.server.status)
        self.end_headers()

    def log_message(self, *_: object) -> None:
        return


class TestBootProbe(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        self.container = bin_dir / "container"
        self._container(FAKE_CONTAINER)
        (self.root / "venv" / "bin").mkdir(parents=True)
        (self.root / "venv" / "bin" / "python").symlink_to(sys.executable)
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HTTP_PROXY": DEAD_PROXY,
            "http_proxy": DEAD_PROXY,
            "STUB_RESTARTING_ERROR": RESTARTING,
        }
        self.env.pop("NO_PROXY", None)
        self.env.pop("no_proxy", None)
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Health)
        self.server.status = 200
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def _attempt(self, port: int) -> tuple[bool, bool]:
        """
        Args:
            port: where the probe looks for the engine.

        Returns:
            Whether the wait stops after this attempt, and whether it fails.
        """
        task = next(task for task in _tasks() if task.get("name") == WAIT)
        command = _render(
            task,
            task["ansible.builtin.shell"],
            {
                "LIBRETRANSLATE_ENGINE_LOCAL_CID": "engine",
                "LIBRETRANSLATE_ENGINE_PORT": port,
            },
        )
        self.assertEqual(
            task["args"]["stdin"], "{{ lookup('file', 'python/health_ready.py') }}"
        )
        run = subprocess.run(
            ["/bin/sh", "-c", command],
            cwd=self.root,
            env=self.env,
            input=read_text(str(HEALTH)),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        result = {
            "libretranslate_engine_boot": {
                "rc": run.returncode,
                "stdout": run.stdout,
                "stderr": run.stderr,
            }
        }
        return tuple(
            _render(task, f"{{{{ {task[key]} }}}}", result) == "True"
            for key in ("until", "failed_when")
        )

    def _container(self, fixture: Path) -> None:
        shutil.copy(fixture, self.container)

    def test_a_booted_engine_ends_the_wait(self) -> None:
        self.assertEqual(self._attempt(self.server.server_address[1]), (True, False))

    def test_a_failing_health_endpoint_keeps_waiting(self) -> None:
        self.server.status = 503

        self.assertFalse(self._attempt(self.server.server_address[1])[0])

    def test_an_engine_still_in_its_boot_install_keeps_waiting(self) -> None:
        closed = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Health)
        port = closed.server_address[1]
        closed.server_close()

        self.assertFalse(self._attempt(port)[0])

    def test_a_restarting_container_fails_the_wait_after_one_try(self) -> None:
        self._container(FAKE_RESTARTING)

        self.assertEqual(self._attempt(self.server.server_address[1]), (True, True))

    def test_a_killed_exec_fails_the_wait_after_one_try(self) -> None:
        self._container(FAKE_KILLED)

        self.assertEqual(self._attempt(self.server.server_address[1]), (True, True))


if __name__ == "__main__":
    unittest.main()
