# covers: roles/svc-k8s-api/files/shell/probe.sh utils/kubernetes/probe/pods.py
"""What the test pods run, in a real shell.

``nslookup`` and ``nc`` are stand-ins that follow the state of the cluster the
case describes. ``sleep`` returns at once.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.kubernetes.probe.pods import (
    ATTEMPTS,
    CLOSED_PORT,
    ENVIRONMENT,
    NOT_CLOSED,
    OPEN_PORT,
    UNASKED_PORT,
    UNREACHED,
)

PROGRAM = read_text(str(PROJECT_ROOT / "roles/svc-k8s-api/files/shell/probe.sh"))
NAME, RESOLVER, SERVER = "x.check.svc.cluster.local", "192.0.2.10", "192.0.2.9"
GIVEN = "search check.svc.other.example other.example\nnameserver 192.0.2.53\n"
STATIC = "options ndots:5\n"
FINDS = "finds"


def opened(*ports: int) -> tuple[str, ...]:
    """
    Args:
        ports: the ports the pod reaches at the test server.

    Returns:
        The state the stand-in for ``nc`` reads.
    """
    return tuple(f"open-{port}" for port in ports)


class TestProbeProgram(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "bin").mkdir()
        fixtures = Path(__file__).with_name("fixtures")
        for name in ("nslookup", "nc", "sleep"):
            program = self.root / "bin" / name
            program.write_text(read_text(str(fixtures / f"{name}.sh")))
            program.chmod(0o755)
        (self.root / "resolv.conf").write_text(GIVEN + STATIC)

    def _run(self, function: str, *arguments: str, state: tuple[str, ...] = ()) -> int:
        """
        Args:
            function: the function of the program.
            arguments: what it is given.
            state: what the stand-ins find.

        Returns:
            The exit code of the program.
        """
        for name in state:
            (self.root / name).touch()
        program = PROGRAM.replace("/dev/termination-log", "message")
        program = program.replace("/etc/resolv.conf", "resolv.conf")
        return subprocess.run(
            ["sh", "-c", program, "sh", function, *arguments],
            cwd=self.root,
            env={
                "PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "EXPECTED_NAME": NAME,
                "EXPECTED_RESOLVER": RESOLVER,
                "EXPECTED_SERVER": SERVER,
                **{item["name"]: item["value"] for item in ENVIRONMENT},
            },
            check=False,
        ).returncode

    def test_both_ports_have_to_be_reached_before_a_policy_exists(self) -> None:
        self.assertEqual(UNREACHED, self._run("reached", SERVER))
        one = opened(CLOSED_PORT)
        self.assertEqual(UNREACHED, self._run("reached", SERVER, state=one))
        both = opened(UNASKED_PORT)
        self.assertEqual(0, self._run("reached", SERVER, state=both))

    def test_only_the_open_port_may_be_left_behind_the_policies(self) -> None:
        self.assertEqual(1, self._run("closed", SERVER))
        self.assertEqual(0, self._run("closed", SERVER, state=opened(OPEN_PORT)))
        for port in (CLOSED_PORT, UNASKED_PORT):
            with self.subTest(port=port):
                self.assertEqual(1, self._run("closed", SERVER, state=opened(port)))
                (self.root / f"open-{port}").unlink()

    def test_the_first_trial_ends_well_once_the_name_is_found(self) -> None:
        self.assertEqual(0, self._run("found", NAME, RESOLVER, state=(FINDS,)))

    def test_the_first_trial_leaves_what_the_cluster_gave_the_pod(self) -> None:
        self.assertEqual(UNREACHED, self._run("found", NAME, RESOLVER))
        self.assertEqual(GIVEN, read_text(str(self.root / "message")))
        asked = read_text(str(self.root / "asked")).splitlines()
        self.assertEqual(ATTEMPTS, len(asked))

    def test_the_second_trial_tells_the_three_states_apart(self) -> None:
        asked = ("still_found", NAME, RESOLVER, SERVER)
        self.assertEqual(UNREACHED, self._run(*asked))
        self.assertEqual(0, self._run(*asked, state=(FINDS,)))
        reached = opened(UNASKED_PORT)
        self.assertEqual(NOT_CLOSED, self._run(*asked, state=reached))


if __name__ == "__main__":
    unittest.main()
