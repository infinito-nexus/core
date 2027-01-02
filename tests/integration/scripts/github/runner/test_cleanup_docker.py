from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "scripts" / "github" / "runner" / "cleanup_docker.sh"
DOCKER_STUB = Path(__file__).parent / "fixtures" / "cleanup_docker" / "docker.sh"


def pruned_kinds(runner_environment: str | None) -> set[str]:
    """
    Args:
        runner_environment: value of RUNNER_ENVIRONMENT, None leaves it unset.

    Returns:
        The docker objects that were pruned.
    """
    with tempfile.TemporaryDirectory() as tmp:
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir()
        (bin_dir / "docker").symlink_to(DOCKER_STUB)
        log = Path(tmp) / "docker.log"
        log.touch()
        env = {
            key: value
            for key, value in os.environ.items()
            if key not in ("BASH_ENV", "RUNNER_ENVIRONMENT")
        }
        env.update(
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            STUB_LOG=str(log),
        )
        if runner_environment is not None:
            env["RUNNER_ENVIRONMENT"] = runner_environment
        subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, check=True)
        calls = log.read_text().splitlines()  # nocheck: cache-read  stub call log
    return {call.split()[0] for call in calls if call.split()[1] == "prune"}


class TestCleanupDocker(unittest.TestCase):
    def test_a_machine_that_ends_with_its_job_is_not_cleaned(self) -> None:
        self.assertEqual(pruned_kinds("github-hosted"), set())

    def test_every_other_machine_is_cleaned(self) -> None:
        for answer in ("self-hosted", "github-hosted-2", "", None):
            with self.subTest(runner_environment=answer):
                self.assertEqual(
                    pruned_kinds(answer), {"buildx", "builder", "image", "container"}
                )


if __name__ == "__main__":
    unittest.main()
