from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

GATE = (
    PROJECT_ROOT
    / "roles"
    / "sys-svc-compose"
    / "files"
    / "shell"
    / "compose"
    / "containers_ready.sh"
)
STUB = Path(__file__).parent / "fixtures" / "containers_ready_container.sh"
HEALTHY_FOR_AN_HOUR = {
    "status": "running",
    "code": 0,
    "restarts": 0,
    "health": "none",
    "up_for": 3600,
}


def _started(seconds_ago: int) -> str:
    moment = datetime.now(UTC) - timedelta(seconds=seconds_ago)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.123456789Z")


def _row(name: str, **changed: object) -> str:
    """
    Args:
        name: the container name; its id is the name behind ``id-``.
        changed: the fields that differ from :data:`HEALTHY_FOR_AN_HOUR`; ``up_for``
            counts the seconds since the last start.

    Returns:
        One inspect row of the stub.
    """
    row = {**HEALTHY_FOR_AN_HOUR, **changed}
    seen = [row[field] for field in ("status", "code", "restarts", "health")]
    return " ".join(
        map(str, [f"id-{name}", f"/{name}", *seen, _started(row["up_for"])])
    )


class TestContainersReady(unittest.TestCase):
    def _run(self, *rows: str, **override: str) -> subprocess.CompletedProcess:
        """
        Args:
            rows: the containers of the project, as :func:`_row` writes them.
            override: environment entries that differ from a normal look.
        """
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "container").symlink_to(STUB)
            env = {
                "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                "PROJECT": "demo",
                "STEADY_SECONDS": "10",
                "CALL_TIMEOUT": "15",
                "UP_FAILED": "False",
                "FAKE_STATES": "\n".join(rows),
                "FAKE_PS_FAILS": "",
                "FAKE_INSPECT_FAILS": "",
            }
            env.update(override)
            return subprocess.run(
                ["bash", str(GATE)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

    def _named(self, done: subprocess.CompletedProcess) -> list[str]:
        return [
            target
            for line in done.stderr.splitlines()
            if line.startswith("diagnose:")
            for target in line.split()[1:]
        ]

    def test_containers_that_do_not_fail_pass_at_once(self) -> None:
        cases = {
            "fresh": _row("web", up_for=0),
            "healthy": _row("web", health="healthy", up_for=0),
            "still starting": _row("web", health="starting", up_for=0),
            "finished": _row("init", status="exited"),
            "recovered": _row("web", restarts=4, up_for=60),
            "one-shot without a restart": _row("init", status="exited", code=1),
        }
        for case, row in cases.items():
            with self.subTest(case=case):
                done = self._run(row)
                self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_a_project_without_containers_passes(self) -> None:
        self.assertEqual(self._run().returncode, 0)

    def test_a_failing_container_keeps_the_caller_looking(self) -> None:
        cases = {
            "restarting": (
                _row("web", status="restarting", code=3, restarts=2),
                "web restarts after exit code 3",
            ),
            "unhealthy": (_row("web", health="unhealthy"), "web is unhealthy"),
            "between two crashes": (
                _row("web", code=3, restarts=2, up_for=1),
                "web restarted 2 times and is up for less than 10 seconds",
            ),
        }
        for case, (row, reason) in cases.items():
            with self.subTest(case=case):
                done = self._run(_row("db"), row)
                self.assertEqual(done.returncode, 1)
                self.assertIn(reason, done.stderr)
                self.assertEqual(self._named(done), ["id=id-web"])

    def test_a_container_that_gave_up_restarting_is_terminal(self) -> None:
        done = self._run(
            _row("web", status="exited", code=3, restarts=5),
            _row("api", health="unhealthy"),
        )
        self.assertEqual(done.returncode, 2)
        self.assertIn("web ended with exit code 3 after 5 restarts", done.stderr)
        self.assertEqual(self._named(done), ["id=id-web", "id=id-api"])

    def test_a_container_that_never_started_is_terminal_long_after_the_deploy(
        self,
    ) -> None:
        done = self._run(_row("db"), _row("web", status="created", code=127))
        self.assertEqual(done.returncode, 2)
        self.assertEqual(self._named(done), ["id=id-web"])

    def test_a_failed_compose_up_is_terminal_and_names_what_ended(self) -> None:
        done = self._run(
            _row("init", status="exited", code=3),
            _row("done", status="exited"),
            UP_FAILED="True",
        )
        self.assertEqual(done.returncode, 2)
        self.assertIn("compose up failed for demo", done.stderr)
        self.assertEqual(self._named(done), ["id=id-init"])

    def test_a_container_the_engine_could_not_start_is_named(self) -> None:
        done = self._run(
            _row("web", status="created", code=127),
            _row("waits", status="created"),
            UP_FAILED="True",
        )
        self.assertEqual(done.returncode, 2)
        self.assertIn("web could not be started, exit code 127", done.stderr)
        self.assertEqual(self._named(done), ["id=id-web"])

    def test_a_failed_compose_up_without_a_container_is_terminal(self) -> None:
        done = self._run(UP_FAILED="True")
        self.assertEqual(done.returncode, 2)
        self.assertEqual(self._named(done), [])

    def test_an_unreadable_engine_is_looked_at_again_unless_up_failed(self) -> None:
        for fault in ("FAKE_PS_FAILS", "FAKE_INSPECT_FAILS"):
            with self.subTest(fault=fault):
                done = self._run(_row("web"), **{fault: "1"})
                self.assertEqual(done.returncode, 1)
                self.assertIn("not readable", done.stderr)
                final = self._run(_row("web"), UP_FAILED="True", **{fault: "1"})
                self.assertEqual(final.returncode, 2)

    def test_an_unreadable_start_time_never_counts_as_steady(self) -> None:
        done = self._run("id-web /web running 3 2 none <no value>")
        self.assertEqual(done.returncode, 1)


if __name__ == "__main__":
    unittest.main()
