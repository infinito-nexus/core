from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.env.parser import parse_static_env

from ._migration_helpers import DEFAULTS, FIXTURES, HELPER, TAG, copied_helper

TREE_DOMAIN = parse_static_env(DEFAULTS)["INFINITO_DOMAIN"]
BASELINE_DOMAIN = f"baseline-{TREE_DOMAIN}"


def _pass2(helper: Path, baseline_env: str) -> tuple[int, str, str]:
    """Args:
        helper: the migration.sh under test.
        baseline_env: the .env pass 1 left in the baseline checkout.

    Returns:
        the pass 2 rc, the INFINITO_DOMAIN the upgrade command saw, and the
        one the .env regeneration saw.
    """
    with tempfile.TemporaryDirectory() as raw:
        baseline = Path(raw)
        (baseline / ".env").write_text(baseline_env, encoding="utf-8")
        result = subprocess.run(
            ["bash", str(FIXTURES / "pass2.sh"), str(helper)],
            env={
                **os.environ,
                "INFINITO_DOMAIN": TREE_DOMAIN,
                "INFINITO_MIGRATION_BASELINE": TAG,
                "BASELINE_DIR": str(baseline),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        seen, regenerated = (
            read_text(str(baseline / name)).strip()
            if (baseline / name).exists()
            else ""
            for name in ("upgrade", "dotenv")
        )
    return result.returncode, seen, regenerated


class TestMigrationPass2Domain(unittest.TestCase):
    def test_the_upgrade_runs_on_the_domain_the_baseline_resolved(self) -> None:
        rc, seen, regenerated = _pass2(HELPER, f"INFINITO_DOMAIN={BASELINE_DOMAIN}\n")
        self.assertEqual(rc, 0)
        self.assertEqual(seen, BASELINE_DOMAIN)
        self.assertEqual(regenerated, BASELINE_DOMAIN)

    def test_a_baseline_without_a_domain_fails_before_the_upgrade(self) -> None:
        rc, seen, regenerated = _pass2(HELPER, "INFINITO_DISTRO=debian\n")
        self.assertNotEqual(rc, 0)
        self.assertEqual(seen, "")
        self.assertEqual(regenerated, "")

    def test_negative_control_without_the_export_the_tree_domain_leaks(
        self,
    ) -> None:
        source = read_text(str(HELPER))
        kept = source.replace('export INFINITO_DOMAIN="${domain}"', ":")
        self.assertNotEqual(kept, source)
        with tempfile.TemporaryDirectory() as root:
            helper = copied_helper(root, kept)
            rc, seen, _ = _pass2(helper, f"INFINITO_DOMAIN={BASELINE_DOMAIN}\n")
        self.assertEqual(rc, 0)
        self.assertEqual(seen, TREE_DOMAIN)


if __name__ == "__main__":
    unittest.main()
