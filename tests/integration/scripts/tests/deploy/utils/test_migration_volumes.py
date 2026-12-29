from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.github.variant.baseline import BASELINE_FLOOR

from ._migration_helpers import (
    COMPAT,
    TEARDOWN,
    TEARDOWN_DROP,
    TEARDOWN_KEEP,
    checkout_fixups,
    patched_compat,
    reread,
    stages_at,
    stages_here,
    teardown,
)


class TestBaselineStackVolumesKept(unittest.TestCase):
    def test_the_floor_release_keeps_the_stack_volumes_after_the_fixup(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            if not stages_at(BASELINE_FLOOR, root):
                self.skipTest(f"{BASELINE_FLOOR} is not fetched")
            before = read_text(str(root / TEARDOWN))
            result = checkout_fixups(root, COMPAT)
            after = reread(root / TEARDOWN)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(TEARDOWN_DROP, before)
        self.assertNotIn(TEARDOWN_DROP, after)
        self.assertIn(TEARDOWN_KEEP, after)

    def test_a_baseline_without_the_teardown_fails_the_fixup_loudly(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            stages_here(root)
            teardown(root, f"compose.run({TEARDOWN_KEEP})\n")
            result = checkout_fixups(root, COMPAT)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("teardown", result.stderr)

    def test_negative_control_without_the_fixup_the_teardown_drops_the_volumes(
        self,
    ) -> None:
        source = read_text(str(COMPAT))
        kept = source.replace("\tbaseline-stack-volumes-kept\n", "")
        self.assertNotEqual(kept, source)
        with tempfile.TemporaryDirectory() as raw:
            root, compat = patched_compat(raw, kept)
            stages_here(root)
            result = checkout_fixups(root, compat)
            after = reread(root / TEARDOWN)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(TEARDOWN_DROP, after)


if __name__ == "__main__":
    unittest.main()
