from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

ROLE = PROJECT_ROOT / "roles/sys-svc-compose"
WAIT = ROLE / "files/shell/database_ready.sh"
FIXTURES = ROLE / "tests/integration/python/fixtures/database"
STAND_INS = {"container": "container.sh", "date": "clock.sh", "sleep": "clock.sh"}
LIMIT = 3600


class TestDatabaseReady(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name, stand_in in STAND_INS.items():
            (self.bin / name).symlink_to(FIXTURES / stand_in)

    def wait(self, *states: str, limit: int = LIMIT) -> tuple[int, str, int]:
        """Args:
            states: the states of the container, see its stand-in.
            limit: how many seconds the database may take.

        Returns:
            The exit code, the output and the seconds the wait took by the
            clock of the stand-in.
        """
        (self.root / "states").write_text("\n".join(states) + "\n", encoding="utf-8")
        (self.root / "calls").write_text("", encoding="utf-8")
        (self.root / "clock").write_text("0\n", encoding="utf-8")
        done = subprocess.run(
            ["/bin/bash", str(WAIT)],
            env={
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "STUB_ROOT": str(self.root),
                "CONTAINER": "mariadb",
                "SWITCH_SECONDS": str(limit),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        seconds = int(read_text(str(self.root / "clock")))
        return done.returncode, done.stdout + done.stderr, seconds

    def assert_stops_at_once(self, state: str, reason: str) -> None:
        """Args:
        state: the state that follows ten seconds of a normal start.
        reason: what the output says about it.
        """
        code, output, seconds = self.wait("5 running starting 0", f"1 {state}")
        self.assertEqual((2, 10), (code, seconds), output)
        self.assertIn(reason, output)

    def test_a_long_upgrade_is_waited_for(self) -> None:
        code, output, seconds = self.wait(
            "157 running starting 0", "1 running healthy 0"
        )
        self.assertEqual((0, 314), (code, seconds), output)
        self.assertIn("mariadb is healthy after 314 seconds", output)

    def test_a_healthy_database_costs_no_time(self) -> None:
        self.assertEqual((0, 0), self.wait("1 running healthy 0")[::2])

    def test_the_restarts_of_earlier_days_do_not_count(self) -> None:
        code, output, _ = self.wait("5 running starting 7", "1 running healthy 7")
        self.assertEqual(0, code, output)

    def test_a_container_that_is_only_created_is_waited_for(self) -> None:
        code, output, _ = self.wait("5 created starting 0", "1 running healthy 0")
        self.assertEqual(0, code, output)

    def test_an_engine_that_does_not_answer_is_asked_again(self) -> None:
        code, output, _ = self.wait("5 silent", "1 running healthy 0")
        self.assertEqual(0, code, output)

    def test_an_unhealthy_database_ends_the_wait(self) -> None:
        self.assert_stops_at_once("running unhealthy 0", "is unhealthy")

    def test_a_database_that_exits_ends_the_wait(self) -> None:
        self.assert_stops_at_once("exited unhealthy 0", "stopped while it was starting")

    def test_a_database_between_two_starts_ends_the_wait(self) -> None:
        self.assert_stops_at_once("restarting starting 0", "stopped while")

    def test_a_database_that_started_again_ends_the_wait(self) -> None:
        self.assert_stops_at_once("running starting 1", "restarted while")

    def test_a_database_that_is_gone_ends_the_wait(self) -> None:
        self.assert_stops_at_once("gone", "is gone")

    def test_a_database_without_a_health_check_ends_the_wait(self) -> None:
        self.assert_stops_at_once("running none 0", "has no health check")

    def test_the_limit_ends_the_wait_for_a_database_that_never_gets_ready(self) -> None:
        code, output, seconds = self.wait("1 running starting 0", limit=60)
        self.assertEqual((1, 60), (code, seconds), output)
        self.assertIn("not healthy after 60 seconds: running, health starting", output)

    def test_the_limit_ends_the_wait_for_a_silent_engine(self) -> None:
        code, output, seconds = self.wait("1 silent", limit=60)
        self.assertEqual((1, 60), (code, seconds), output)
        self.assertIn("Cannot connect to the Docker daemon", output)


if __name__ == "__main__":
    unittest.main()
