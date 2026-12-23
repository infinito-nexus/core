from __future__ import annotations

import os
import subprocess
import unittest

from utils.cache.files import PROJECT_ROOT

SHIMS = ("image_versions.sh", "repository_refs.sh", "version_sources.sh")


class TestUpdaterShimsRequireTheMode(unittest.TestCase):
    def test_a_shim_run_without_update_pins_aborts_naming_the_key(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "UPDATE_PINS"}
        for shim in SHIMS:
            with self.subTest(shim=shim):
                result = subprocess.run(
                    [
                        "bash",
                        str(PROJECT_ROOT / "scripts" / "github" / "update" / shim),
                        "--dry-run",
                    ],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("UPDATE_PINS", result.stderr)
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
