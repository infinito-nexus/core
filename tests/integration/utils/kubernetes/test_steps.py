# covers: utils/kubernetes/steps.py tests/unit/python/utils/kubernetes/fixtures/say.sh
from __future__ import annotations

import subprocess
import unittest
import unittest.mock as mock

from utils import PROJECT_ROOT
from utils.kubernetes import steps

FIXTURES = PROJECT_ROOT / "tests/unit/python/utils/kubernetes/fixtures"


def _as_the_cluster_starts_it(command: list[str]) -> list[str]:
    """
    Args:
        command: the command of a container.

    Returns:
        The same after Kubernetes turned each escaped ``$$`` into ``$``.
    """
    return [part.replace("$$", "$") for part in command]


class TestStepCommand(unittest.TestCase):
    def test_the_program_runs_in_a_pod_with_its_arguments(self) -> None:
        with mock.patch.object(steps, "PROGRAMS", FIXTURES):
            command = steps.step_command("say.sh", "one $(X)", "two")
        done = subprocess.run(
            _as_the_cluster_starts_it(command),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(("one $(X) then two\n", ""), (done.stdout, done.stderr))


if __name__ == "__main__":
    unittest.main()
