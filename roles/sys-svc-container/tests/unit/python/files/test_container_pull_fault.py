# covers: roles/sys-svc-container/files/python/container.py
from __future__ import annotations

import contextlib
import importlib.util
import io
import subprocess
import unittest
from itertools import pairwise
from unittest.mock import patch

from . import PROJECT_ROOT

CONTAINER_PY = (
    PROJECT_ROOT / "roles" / "sys-svc-container" / "files" / "python" / "container.py"
)
SPEC = importlib.util.spec_from_file_location("container_pull_fault", CONTAINER_PY)
container = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(container)

IMAGE = "ghcr.io/infinito-nexus/core/mirror/docker.io/mediawiki:1.47.0"
REGISTRY = 'Error response from daemon: Get "https://ghcr.io/v2/": '
FAULTS = (
    REGISTRY + "net/http: request canceled (Client.Timeout exceeded while "
    "awaiting headers)",
    REGISTRY + "net/http: TLS handshake timeout",
    REGISTRY + "dial tcp 192.0.2.1:443: i/o timeout",
    REGISTRY + "read tcp 192.0.2.2:5000->192.0.2.1:443: read: connection reset by peer",
)
REFUSALS = (
    "Error response from daemon: manifest unknown",
    REGISTRY + "denied: requested access to the resource is denied",
)


def _pull(answers: list[tuple[int, str]]) -> tuple[int, int, str, list[float]]:
    """
    Args:
        answers: exit code and stderr of ``docker pull`` per call; the last
            one repeats.

    Returns:
        The number of pulls, the exit code of the wrapper, zero when it went
        on, what it wrote to stderr, and the seconds it waited each time.
    """
    left = list(answers)

    def run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        rc, err = left.pop(0) if len(left) > 1 else left[0]
        return subprocess.CompletedProcess(cmd, rc, "", err)

    stderr = io.StringIO()
    code = 0
    with (
        patch.object(container.subprocess, "run", side_effect=run) as pulls,
        patch("time.sleep") as sleep,
        contextlib.redirect_stderr(stderr),
    ):
        try:
            container.docker_pull(IMAGE)
        except SystemExit as exc:
            code = int(exc.code)
    waits = [call.args[0] for call in sleep.call_args_list]
    return pulls.call_count, code, stderr.getvalue(), waits


class TestContainerPullFault(unittest.TestCase):
    def test_a_pull_goes_on_after_one_short_network_fault(self) -> None:
        for fault in FAULTS:
            with self.subTest(fault=fault):
                pulls, code, _, _ = _pull([(1, fault), (0, "")])
                self.assertEqual((pulls, code), (2, 0))

    def test_an_answer_of_the_registry_is_final(self) -> None:
        for refusal in REFUSALS:
            with self.subTest(refusal=refusal):
                pulls, code, stderr, waits = _pull([(1, refusal), (0, "")])
                self.assertEqual((pulls, code, waits), (1, 2, []))
                self.assertIn(refusal, stderr)

    def test_a_registry_that_stays_away_fails_with_its_reason(self) -> None:
        pulls, code, stderr, _ = _pull([(1, FAULTS[0])])
        self.assertGreater(pulls, 1)
        self.assertEqual(code, 2)
        self.assertIn(f"docker pull failed for {IMAGE}: {FAULTS[0]}", stderr)

    def test_every_new_try_waits_longer_than_the_one_before(self) -> None:
        pulls, _, _, waits = _pull([(1, FAULTS[0])])
        self.assertEqual(len(waits), pulls - 1)
        for shorter, longer in pairwise([0, *waits]):
            self.assertGreater(longer, shorter)


if __name__ == "__main__":
    unittest.main()
