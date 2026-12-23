from __future__ import annotations

import ast
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.github.variant.baseline import BASELINE_FLOOR

from ._migration_helpers import (
    COMPAT,
    SWARM_BENCH,
    checkout_fixups,
    placed,
    reread,
    stages_at,
    stages_here,
)


def _rounds(root: Path, failing: str) -> tuple[int, list[str]]:
    """Args:
        root: the fixed-up stand-in baseline checkout.
        failing: the step that fails, empty for none.

    Returns:
        the exit status of its swarm bench and the steps it took.
    """
    done = subprocess.run(
        [sys.executable, str(root / SWARM_BENCH), failing],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stdout.splitlines()


class TestBaselineSwarmSinglePass(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_every_round_deploys_once_without_drill_and_update(self) -> None:
        stages_here(self.root)
        result = checkout_fixups(self.root, COMPAT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(_rounds(self.root, ""), (0, ["deploy 0", "deploy 1"]))

    def test_a_failed_deploy_still_ends_the_bench(self) -> None:
        stages_here(self.root)
        result = checkout_fixups(self.root, COMPAT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(_rounds(self.root, "deploy 0"), (1, ["deploy 0"]))

    def test_the_floor_release_takes_the_fixup_and_stays_valid_python(self) -> None:
        if not stages_at(BASELINE_FLOOR, self.root):
            self.skipTest(f"{BASELINE_FLOOR} is not fetched")
        result = checkout_fixups(self.root, COMPAT)
        self.assertEqual(result.returncode, 0, result.stderr)
        ast.parse(reread(self.root / SWARM_BENCH))

    def test_a_bench_without_the_drill_gate_fails_the_fixup_loudly(self) -> None:
        stages_here(self.root)
        placed(self.root, SWARM_BENCH, "print('deploy')\n")
        result = checkout_fixups(self.root, COMPAT)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(SWARM_BENCH), result.stderr)


if __name__ == "__main__":
    unittest.main()
