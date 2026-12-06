from __future__ import annotations

import os
import subprocess
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

HELPER = Path(PROJECT_ROOT) / "scripts" / "meta" / "env" / "container_cpu.sh"
PROBE = Path(__file__).parent / "fixtures" / "container_cpu.sh"
WORKER_KEYS = ("INFINITO_WORKER_CPU", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS")
INHERITED_KEYS = (*WORKER_KEYS, "BASH_ENV")


def probe(cpus: str, **worker: str) -> list[str]:
    """
    Args:
        cpus: ``taskset -c`` list the caller of the helper is pinned to.
        worker: worker variables the caller exports.

    Returns:
        The ``docker exec`` flags the helper builds, then ``pin=<command>``.
    """
    env = {k: v for k, v in os.environ.items() if k not in INHERITED_KEYS}
    done = subprocess.run(
        ["taskset", "-c", cpus, "bash", str(PROBE), str(HELPER)],
        env={**env, **worker},
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.splitlines()


class TestContainerCpu(unittest.TestCase):
    def test_the_container_command_takes_the_callers_cores(self) -> None:
        self.assertEqual(probe("0-1")[-1], "pin=taskset -c 0-1")

    def test_the_worker_sizes_reach_the_container(self) -> None:
        self.assertEqual(
            probe("0", INFINITO_WORKER_CPU="16", OMP_NUM_THREADS="16")[:-1],
            ["-e", "INFINITO_WORKER_CPU=16", "-e", "OMP_NUM_THREADS=16"],
        )

    def test_unset_worker_sizes_add_no_flag(self) -> None:
        self.assertEqual(probe("0"), ["pin=taskset -c 0"])


if __name__ == "__main__":
    unittest.main()
