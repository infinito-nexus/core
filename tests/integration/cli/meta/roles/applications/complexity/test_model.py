from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

from tests.utils import PROJECT_ROOT

_ROWS = [(f"web-app-{index}", index % 3) for index in range(12)]
_SCRIPT = (
    "import json, sys\n"
    "from cli.meta.roles.applications.complexity.model import _tiebreaker\n"
    "rows = json.loads(sys.argv[1])\n"
    "print(json.dumps(sorted(rows, key=lambda row: _tiebreaker(*row))))\n"
)


def _order(hash_seed: str, discovery_seed: str) -> list[list]:
    """Args:
    hash_seed: the PYTHONHASHSEED of the fresh interpreter.
    discovery_seed: its INFINITO_DISCOVERY_SEED, empty for an unseeded draw.

    Returns:
        the rows in the order the tie-breaker sorts them in that interpreter.
    """
    env = {
        **os.environ,
        "PYTHONHASHSEED": hash_seed,
        "INFINITO_DISCOVERY_SEED": discovery_seed,
    }
    out = subprocess.run(
        [sys.executable, "-c", _SCRIPT, json.dumps(_ROWS)],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(out)


class TestTiebreakerAcrossProcesses(unittest.TestCase):
    def test_a_seeded_order_is_the_same_in_every_interpreter(self) -> None:
        self.assertEqual(_order("1", "46091951417"), _order("2", "46091951417"))

    def test_an_unseeded_order_differs_between_interpreters(self) -> None:
        self.assertNotEqual(_order("1", ""), _order("1", ""))
