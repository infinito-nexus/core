from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-espocrm/files/shell/sidecar_boot.sh"
STUBS = Path(__file__).resolve().parent / "fixtures" / "sidecar_boot"
OVERLAP_WINDOW = 3


class TestSidecarBoot(unittest.TestCase):
    def setUp(self) -> None:
        self.scratch = tempfile.TemporaryDirectory()
        root = Path(self.scratch.name)
        self.app = root / "app"
        (self.app / "data").mkdir(parents=True)
        self.bin = root / "bin"
        self.bin.mkdir()
        shutil.copy(STUBS / "entrypoint-utils.sh", self.bin)
        shutil.copy(STUBS / "php", self.bin)
        (self.bin / "php").chmod(0o755)
        self.trace = root / "trace.log"
        self.trace.touch()
        self.running: list[subprocess.Popen] = []

    def tearDown(self) -> None:
        for process in self.running:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        self.scratch.cleanup()

    def _release(self, tag: str) -> Path:
        """
        Args:
            tag: Name of the sidecar whose stubbed applyConfigEnv waits.

        Returns:
            The file whose existence lets that sidecar's write finish.
        """
        return Path(self.scratch.name) / f"{tag}.release"

    def _start(
        self, tag: str, script: str, released: bool, php_seconds: float
    ) -> subprocess.Popen:
        """
        Args:
            tag: Name the stubs write into the trace for this sidecar.
            script: PHP script name handed to sidecar_boot.sh.
            released: Whether the stubbed applyConfigEnv may finish at once;
                otherwise it holds its write until the test touches
                :meth:`_release` of *tag*.
            php_seconds: How long the stubbed php process keeps running.

        Returns:
            The started sidecar_boot.sh process, leader of its own session.
        """
        if released:
            self._release(tag).touch()
        env = {
            **os.environ,
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "SIDECAR_TAG": tag,
            "TRACE": str(self.trace),
            "RELEASE": str(self._release(tag)),
            "PHP_SECONDS": str(php_seconds),
        }
        process = subprocess.Popen(
            ["bash", str(SCRIPT), script],
            cwd=self.app,
            env=env,
            start_new_session=True,
        )
        self.running.append(process)
        return process

    def _lines(self) -> list[str]:
        with self.trace.open() as trace:
            return trace.read().splitlines()

    def _wait_for(self, line: str) -> None:
        deadline = time.monotonic() + 10
        while line not in self._lines():
            self.assertLess(time.monotonic(), deadline, f"never traced: {line}")
            time.sleep(0.05)

    def test_two_sidecars_never_apply_their_config_at_the_same_time(self) -> None:
        daemon = self._start("daemon", "daemon.php", False, 0)
        self._wait_for("daemon start")
        websocket = self._start("websocket", "websocket.php", True, 0)
        time.sleep(OVERLAP_WINDOW)
        self.assertNotIn("websocket start", self._lines())

        self._release("daemon").touch()
        self.assertEqual(daemon.wait(timeout=20), 0)
        self.assertEqual(websocket.wait(timeout=20), 0)
        writes = [line for line in self._lines() if " php " not in line]
        self.assertEqual(
            writes,
            ["daemon start", "daemon end", "websocket start", "websocket end"],
        )
        self.assertIn("daemon php /var/www/html/daemon.php", self._lines())
        self.assertIn("websocket php /var/www/html/websocket.php", self._lines())

    def test_a_running_sidecar_does_not_keep_the_other_from_applying(self) -> None:
        self._start("daemon", "daemon.php", True, 60)
        self._wait_for("daemon php /var/www/html/daemon.php")

        websocket = self._start("websocket", "websocket.php", True, 0)
        self.assertEqual(websocket.wait(timeout=10), 0)
        self.assertIn("websocket end", self._lines())

    def test_a_sidecar_killed_mid_write_does_not_block_the_next(self) -> None:
        killed = self._start("daemon", "daemon.php", False, 0)
        self._wait_for("daemon start")
        os.killpg(killed.pid, signal.SIGKILL)
        killed.wait()

        websocket = self._start("websocket", "websocket.php", True, 0)
        self.assertEqual(websocket.wait(timeout=10), 0)
        self.assertNotIn("daemon end", self._lines())
        self.assertIn("websocket end", self._lines())


if __name__ == "__main__":
    unittest.main()
