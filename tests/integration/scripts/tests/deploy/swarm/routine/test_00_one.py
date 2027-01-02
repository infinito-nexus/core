# covers: scripts/tests/deploy/swarm/routine/00_one.sh
from __future__ import annotations

import os
import subprocess
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

ONE = PROJECT_ROOT / "scripts/tests/deploy/swarm/routine/00_one.sh"
HARNESS = """\
set -euo pipefail
matrix_timeout() { echo 60; }
id() { echo 1000; }
sudo() { printf '%s\\n' "$@"; }
eval "${MATRIX_RUN}"
matrix_run v17.0.0 --part 1/1
"""


def matrix_run(**flavors: str) -> subprocess.CompletedProcess[str]:
    """
    Args:
        flavors: the flavor switch variables the environment holds.

    Returns:
        The run of ``matrix_run`` as a non-root user; stdout holds one
        argument of ``sudo`` per line.
    """
    source = read_text(str(ONE))
    start = source.index("\nmatrix_run() {")
    return subprocess.run(
        ["bash", "-c", HARNESS],
        env={
            "PATH": os.environ["PATH"],
            "HOME": os.environ["HOME"],
            "MATRIX_RUN": source[start : source.index("\n}\n", start) + 3],
            "INFINITO_DISTRO": "debian",
            "MGR": "mgr",
            "MGR_IP": "172.30.0.2",
            "NFS_IP": "172.30.0.3",
            **flavors,
        },
        capture_output=True,
        text=True,
        check=False,
    )


class TestMatrixRun(unittest.TestCase):
    def test_the_environment_of_a_release_has_no_flavor_switch(self) -> None:
        result = matrix_run()
        self.assertEqual(result.returncode, 0, result.stderr)
        arguments = result.stdout.splitlines()
        self.assertIn("INFINITO_IP_FLAVOR_FROM=", arguments)
        self.assertIn("INFINITO_IP_FLAVOR_TO=", arguments)
        self.assertEqual(arguments[-2:], ["--part", "1/1"])

    def test_a_flavor_switch_reaches_the_matrix(self) -> None:
        result = matrix_run(
            INFINITO_IP_FLAVOR_FROM="legacy", INFINITO_IP_FLAVOR_TO="standard"
        )
        arguments = result.stdout.splitlines()
        self.assertIn("INFINITO_IP_FLAVOR_FROM=legacy", arguments)
        self.assertIn("INFINITO_IP_FLAVOR_TO=standard", arguments)


if __name__ == "__main__":
    unittest.main()
