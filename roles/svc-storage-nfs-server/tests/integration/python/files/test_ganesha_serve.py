from __future__ import annotations

import os
import select
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-storage-nfs-server/files/shell/ganesha-serve.sh"
FIXTURES = Path(__file__).parent / "fixtures"
STUBBED = ("systemctl", "journalctl", "date", "sleep")
UNIT = "nfs-ganesha-lock"
ACTIVE, INACTIVE = "0", "3"
FAILURE = "Job for nfs-ganesha-lock.service failed"
START = 1000
BUDGET = 3
PATIENT = 1_000_000
ASLEEP = "asleep\n"
DEADLINE = 20


class TestGaneshaServe(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bin_dir = root / "bin"
        bin_dir.mkdir()
        for name in STUBBED:
            (bin_dir / name).symlink_to(FIXTURES / f"{name}.sh")
        self.log = root / "systemctl.log"
        self.clock = root / "clock"
        self.clock.write_text(f"{START}\n")
        self.server = self.enterContext(socket.socket())
        self.server.bind(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(self.log),
            "STUB_CLOCK": str(self.clock),
            "STUB_FAILURE": "",
        }

    def start(
        self, action: str, active: str, budget: int, failure: str
    ) -> subprocess.Popen[str]:
        process = subprocess.Popen(
            ["bash", str(SCRIPT), UNIT, str(self.port), str(budget), action],
            env={**self.env, "STUB_ACTIVE": active, "STUB_FAILURE": failure},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def serve(self, action: str, active: str, failure: str) -> tuple[int, str, str]:
        process = self.start(action, active, BUDGET, failure)
        out, err = process.communicate(timeout=DEADLINE)
        return process.returncode, out, err

    def seconds_waited(self) -> int:
        return int(self.clock.read_text()) - START  # nocheck: cache-read tempdir

    def state_changes(self) -> list[str]:
        calls = self.log.read_text().splitlines()  # nocheck: cache-read tempdir
        return [call for call in calls if call.split()[0] in ("start", "restart")]

    def test_starting_a_stopped_unit_is_a_change(self) -> None:
        self.server.listen()
        self.assertEqual(
            self.serve("start", INACTIVE, failure=""), (0, "CHANGED\n", "")
        )
        self.assertEqual(self.state_changes(), [f"start {UNIT}"])

    def test_starting_a_running_unit_is_no_change(self) -> None:
        self.server.listen()
        self.assertEqual(self.serve("start", ACTIVE, failure=""), (0, "", ""))

    def test_restarting_a_running_unit_is_a_change(self) -> None:
        self.server.listen()
        self.assertEqual(
            self.serve("restart", ACTIVE, failure=""), (0, "CHANGED\n", "")
        )
        self.assertEqual(self.state_changes(), [f"restart {UNIT}"])

    def test_a_server_that_opens_its_port_late_is_waited_for(self) -> None:
        process = self.start("start", INACTIVE, PATIENT, failure="")
        said, _, _ = select.select([process.stderr], [], [], DEADLINE)
        self.assertTrue(said, "it neither waits nor ends")
        self.assertEqual(
            process.stderr.readline(), ASLEEP, "it gave up before the port opened"
        )
        self.server.listen()
        out, _err = process.communicate(timeout=DEADLINE)
        self.assertEqual((process.returncode, out), (0, "CHANGED\n"))

    def test_a_port_that_stays_closed_fails_once_the_budget_is_spent(self) -> None:
        code, _out, _err = self.serve("start", INACTIVE, failure="")
        self.assertEqual(code, 1)
        self.assertEqual(self.seconds_waited(), BUDGET)

    def test_a_failure_names_the_port_the_cause_the_status_and_the_journal(
        self,
    ) -> None:
        _code, _out, err = self.serve("restart", ACTIVE, failure=FAILURE)
        for reason in (
            str(self.port),
            FAILURE,
            f"status of {UNIT}",
            f"journal of {UNIT}",
        ):
            with self.subTest(reason=reason):
                self.assertIn(reason, err)


if __name__ == "__main__":
    unittest.main()
