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
CPUS = sorted(os.sched_getaffinity(0))
ONE = str(CPUS[0])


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
        if len(CPUS) < 2:
            self.skipTest("the caller may run on one CPU only")
        first, second = CPUS[:2]
        joined = "-" if second == first + 1 else ","
        cores = f"{first}{joined}{second}"
        self.assertEqual(probe(f"{first},{second}")[-1], f"pin=taskset -c {cores}")

    def test_the_worker_sizes_reach_the_container(self) -> None:
        self.assertEqual(
            probe(ONE, INFINITO_WORKER_CPU="16", OMP_NUM_THREADS="16")[:-1],
            ["-e", "INFINITO_WORKER_CPU=16", "-e", "OMP_NUM_THREADS=16"],
        )

    def test_unset_worker_sizes_add_no_flag(self) -> None:
        self.assertEqual(probe(ONE), [f"pin=taskset -c {ONE}"])


if __name__ == "__main__":
    unittest.main()
