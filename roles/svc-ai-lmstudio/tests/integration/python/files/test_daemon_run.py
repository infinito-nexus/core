from __future__ import annotations

import contextlib
import os
import select
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/svc-ai-lmstudio/files/shell/daemon-run.sh"
FIXTURES = Path(__file__).parent / "fixtures"
APP = "/app/"
PORT = "1234"
DEADLINE = 20
NOT_READY = "no ready marker"


class TestDaemonRun(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = read_text(str(SCRIPT))
        self.assertIn(APP, source)
        self.script = self.root / SCRIPT.name
        self.script.write_text(source.replace(APP, f"{self.root}/app/"))
        for name, stub in (
            ("app/llmster", "llmster.sh"),
            ("app/.bundle/lms", "lms.sh"),
            ("bin/date", "date.sh"),
            ("bin/sleep", "sleep.sh"),
        ):
            link = self.root / name
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(FIXTURES / stub)
        self.home = self.root / "home"
        self.home.mkdir()
        self.log = self.root / "events.log"
        self.log.touch()
        self.stderr = self.root / "stderr.log"
        up = self.root / "up"
        os.mkfifo(up)
        self.addCleanup(os.close, os.open(up, os.O_RDWR))
        clock = self.root / "clock"
        clock.write_text("1000\n")
        self.env = {
            "PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.home),
            "LMSTUDIO_PORT": PORT,
            "STUB_LOG": str(self.log),
            "STUB_UP": str(up),
            "STUB_CLOCK": str(clock),
            "STUB_PACE": "1",
            "STUB_HOME": str(self.home / ".lmstudio"),
            "STUB_CRASH": "",
            "STUB_LMS": "0",
        }

    def start(self) -> subprocess.Popen[bytes]:
        with self.stderr.open("wb") as stderr:
            process = subprocess.Popen(
                ["bash", str(self.script)],
                env=self.env,
                stdout=subprocess.PIPE,
                stderr=stderr,
                start_new_session=True,
            )
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(self.kill_session, process.pid)
        return process

    def kill_session(self, leader: int) -> None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(leader, signal.SIGKILL)

    def events(self) -> list[str]:
        return self.log.read_text().splitlines()  # nocheck: cache-read tempdir

    def complaints(self) -> str:
        return self.stderr.read_text()  # nocheck: cache-read tempdir

    def assert_ready_in(self, home: Path) -> None:
        self.env.update(STUB_HOME=str(home), STUB_CRASH="0")
        self.start().wait(timeout=DEADLINE)
        self.assertNotIn(NOT_READY, self.complaints())
        self.assertEqual(len(self.events()), 1, "the server was not started once")

    def test_a_fresh_install_gets_ready_in_the_default_home(self) -> None:
        self.assert_ready_in(self.home / ".lmstudio")

    def test_an_install_of_an_old_release_gets_ready_in_the_cache_home(self) -> None:
        (self.home / ".cache" / "lm-studio").mkdir(parents=True)
        self.assert_ready_in(self.home / ".cache" / "lm-studio")

    def test_the_home_pointer_wins_over_every_other_home(self) -> None:
        (self.home / ".cache" / "lm-studio").mkdir(parents=True)
        moved = self.root / "models disk" / "lmstudio"
        (self.home / ".lmstudio-home-pointer").write_text(f"{moved}\n")
        self.assert_ready_in(moved)

    def test_the_server_listens_on_the_configured_port(self) -> None:
        self.env["STUB_CRASH"] = "0"
        self.start().wait(timeout=DEADLINE)
        (started,) = self.events()
        self.assertIn(f"--port {PORT} ", f"{started} ")

    def test_a_daemon_that_never_reports_ready_is_named_and_still_served(self) -> None:
        self.env.update(STUB_HOME="", STUB_CRASH="0", STUB_PACE="100")
        self.start().wait(timeout=DEADLINE)
        self.assertIn(NOT_READY, self.complaints())
        self.assertEqual(len(self.events()), 1, "the server was not started once")

    def test_a_server_that_does_not_start_ends_the_container_with_its_status(
        self,
    ) -> None:
        self.env["STUB_LMS"] = "7"
        self.assertEqual(self.start().wait(timeout=DEADLINE), 7)

    def test_a_crash_of_the_daemon_ends_the_container_with_its_status(self) -> None:
        self.env["STUB_CRASH"] = "3"
        self.assertEqual(self.start().wait(timeout=DEADLINE), 3)

    def test_a_stopped_container_lets_the_daemon_shut_down_first(self) -> None:
        process = self.start()
        said, _, _ = select.select([process.stdout], [], [], DEADLINE)
        self.assertTrue(said, "the server was not started")
        process.terminate()
        self.assertEqual(process.wait(timeout=DEADLINE), 0)
        self.assertEqual(self.events()[1:], ["llmster stopped"])


if __name__ == "__main__":
    unittest.main()
