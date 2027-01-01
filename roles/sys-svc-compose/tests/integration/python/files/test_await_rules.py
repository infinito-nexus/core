# covers: roles/sys-svc-compose/files/shell/kubernetes/await_rules.sh roles/sys-svc-compose/tests/integration/python/files/fixtures/await_rules_nc.sh
"""The step that keeps an app from starting before its network rules count."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.kubernetes.steps import step_program

LOOKS = 9
NAMES = "192.0.2.53"
GIVEN = f"search x.svc.cluster.local\nnameserver {NAMES}\nnameserver 192.0.2.54\n"


class TestAwaitRules(unittest.TestCase):
    def wait(
        self,
        ruled: str,
        open_at: str = "",
        mute_at: str = "",
        metrics_at: str = "",
    ) -> tuple[int, int]:
        """
        Args:
            ruled: what the step is told about the way to the API.
            open_at: the looks at which the API answers.
            mute_at: the looks at which the name service does not.
            metrics_at: the looks at which its port for metrics answers.

        Returns:
            The exit code of the program and how often it looked.
        """
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "bin").mkdir()
            stub = Path(__file__).with_name("fixtures") / "await_rules_nc.sh"
            (root / "bin/nc").write_text(read_text(str(stub)))
            (root / "bin/nc").chmod(0o755)
            (root / "bin/sleep").symlink_to(shutil.which("true"))
            (root / "resolv.conf").write_text(GIVEN)
            program = step_program("await_rules.sh")
            done = subprocess.run(
                [
                    "sh",
                    "-c",
                    program.replace("/etc/resolv.conf", "resolv.conf"),
                    "sh",
                    str(LOOKS),
                    ruled,
                ],
                cwd=root,
                env={
                    "PATH": f"{root / 'bin'}:{os.environ['PATH']}",
                    "KUBERNETES_SERVICE_HOST": "192.0.2.1",
                    "KUBERNETES_SERVICE_PORT": "443",
                    "API_OPEN_AT": open_at,
                    "NAMES_MUTE_AT": mute_at,
                    "METRICS_OPEN_AT": metrics_at,
                },
                capture_output=True,
                text=True,
                check=False,
            )
            asked = (root / "looks").read_text()  # nocheck: cache-read  own file
        self.assertEqual({NAMES}, set(asked.split()))
        self.assertEqual(done.returncode != 0, bool(done.stderr), done.stderr)
        return done.returncode, len(asked.split())

    def test_it_ends_after_three_closed_looks_in_a_row(self) -> None:
        self.assertEqual((0, 3), self.wait("closed"))
        self.assertEqual((0, 5), self.wait("closed", open_at="1 2"))

    def test_an_open_look_in_between_starts_the_count_anew(self) -> None:
        self.assertEqual((0, 6), self.wait("closed", open_at="3"))

    def test_a_network_that_does_not_work_yet_is_no_proof(self) -> None:
        self.assertEqual((0, 5), self.wait("closed", mute_at="1 2"))
        self.assertEqual((1, LOOKS), self.wait("closed", mute_at="always"))

    def test_a_dead_api_alone_is_no_proof(self) -> None:
        self.assertEqual((0, 5), self.wait("closed", metrics_at="1 2"))
        self.assertEqual((1, LOOKS), self.wait("closed", metrics_at="always"))

    def test_it_fails_when_the_rules_never_count(self) -> None:
        self.assertEqual((1, LOOKS), self.wait("closed", open_at="always"))

    def test_a_pod_that_calls_the_api_waits_for_the_other_rules(self) -> None:
        told = {"open_at": "always", "ruled": "open"}
        self.assertEqual((0, 3), self.wait(**told))
        self.assertEqual((0, 5), self.wait(metrics_at="1 2", **told))
        self.assertEqual((1, LOOKS), self.wait(metrics_at="always", **told))


if __name__ == "__main__":
    unittest.main()
