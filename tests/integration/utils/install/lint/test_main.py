from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.utils import image_slice

_TOOLCHAIN_STAGE = "toolchain"


class TestImageBake(unittest.TestCase):
    def test_the_installer_runs_on_the_slice_the_toolchain_stage_copies(
        self,
    ) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slice_root = Path(tmp.name)
        image_slice.materialise(slice_root, frozenset({_TOOLCHAIN_STAGE}))

        result = subprocess.run(
            [sys.executable, "-S", "-m", "utils.install.lint", "no-such-group"],
            cwd=str(slice_root),
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertNotIn(
            "ModuleNotFoundError",
            result.stderr,
            "utils.install.lint reached for a module the toolchain stage "
            "does not copy; copy it there or keep the installer off it",
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Usage:", result.stderr)

        interpreters = subprocess.run(
            [sys.executable, "-S", "-c", "import utils.install.interpreters"],
            cwd=str(slice_root),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(interpreters.returncode, 0, interpreters.stderr)

    def test_the_slice_holds_the_files_another_stage_hands_over(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        image_slice.materialise(Path(tmp.name), frozenset({_TOOLCHAIN_STAGE}))

        self.assertTrue((Path(tmp.name) / "pyproject.toml").is_file())


if __name__ == "__main__":
    unittest.main()
