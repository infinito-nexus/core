from __future__ import annotations

import subprocess
import sys
import unittest

from utils import PROJECT_ROOT

PROBE = "import sys; sys.path.insert(0, sys.argv[1]); __import__(sys.argv[2])"


def _bare_import(module: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", "-S", "-c", PROBE, str(PROJECT_ROOT), module],
        capture_output=True,
        text=True,
        check=False,
    )


class TestTheSemaphoreRunnerNeedsNoThirdPartyModule(unittest.TestCase):
    def test_the_pinned_submit_imports_without_site_packages(self) -> None:
        done = _bare_import("utils.runner.pinned")
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_negative_control_a_yaml_reader_fails_without_site_packages(self) -> None:
        done = _bare_import("utils.cache.yaml")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("ModuleNotFoundError", done.stderr)


if __name__ == "__main__":
    unittest.main()
