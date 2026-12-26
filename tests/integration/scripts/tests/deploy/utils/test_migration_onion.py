from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

from ._migration_helpers import FIXTURES, HELPER, TAG, copied_helper

HOSTNAME = Path(".onion-identity") / "hs" / "hostname"


def _pass2(
    baseline_onion: str | None, tree_onion: str | None, source: str
) -> tuple[int, str]:
    """
    Args:
        baseline_onion: the onion the baseline checkout minted in pass 1, None for none.
        tree_onion: the onion the tree under test already holds, None for none.
        source: the migration.sh text under test.

    Returns:
        the pass 2 rc and the onion the tree under test holds afterwards, "" for none.
    """
    with tempfile.TemporaryDirectory() as raw:
        tree = Path(raw) / "tree"
        baseline = Path(raw) / "baseline"
        baseline.mkdir()
        (baseline / ".env").write_text(
            "INFINITO_DOMAIN=example.test\n", encoding="utf-8"
        )
        helper = copied_helper(str(tree), source)
        for root, onion in ((baseline, baseline_onion), (tree, tree_onion)):
            if onion is not None:
                (root / HOSTNAME).parent.mkdir(parents=True)
                (root / HOSTNAME).write_text(onion, encoding="utf-8")
        result = subprocess.run(
            ["bash", str(FIXTURES / "pass2.sh"), str(helper)],
            env={
                **os.environ,
                "INFINITO_MIGRATION_BASELINE": TAG,
                "BASELINE_DIR": str(baseline),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        held = read_text(str(tree / HOSTNAME)) if (tree / HOSTNAME).exists() else ""
    return result.returncode, held


class TestMigrationPass2OnionIdentity(unittest.TestCase):
    def test_the_upgrade_keeps_the_onion_the_baseline_minted(self) -> None:
        rc, held = _pass2("baseline.onion", "fresh.onion", read_text(str(HELPER)))
        self.assertEqual(rc, 0)
        self.assertEqual(held, "baseline.onion")

    def test_a_baseline_without_an_identity_leaves_the_tree_alone(self) -> None:
        rc, held = _pass2(None, "fresh.onion", read_text(str(HELPER)))
        self.assertEqual(rc, 0)
        self.assertEqual(held, "fresh.onion")

    def test_negative_control_without_the_carry_the_onion_changes(self) -> None:
        source = read_text(str(HELPER))
        kept = source.replace("\tmigration_carry_onion_identity || rc=$?\n", "\t:\n")
        self.assertNotEqual(kept, source)
        rc, held = _pass2("baseline.onion", "fresh.onion", kept)
        self.assertEqual(rc, 0)
        self.assertEqual(held, "fresh.onion")


if __name__ == "__main__":
    unittest.main()
