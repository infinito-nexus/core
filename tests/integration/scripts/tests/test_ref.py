from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.integration.cli.contributing.changelog.extract._repo import FixtureRepo
from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = "scripts/tests/ref.sh"
TEST = "tests/test_state.py"
OUTER = ("BASH_ENV", "PYTEST_ADDOPTS", "PYTHONPATH")


class TestRef(unittest.TestCase):
    def test_a_test_imports_from_the_ref_and_not_from_the_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            repo = FixtureRepo(Path(scratch))
            for rel in (SCRIPT, "pyproject.toml"):
                repo.write(rel, read_text(str(PROJECT_ROOT / rel)))
            repo.write("scripts/meta/env/load.sh", "")
            repo.write("state.py", "OF = 'ref'\n")
            repo.write(
                TEST, "import state\n\n\ndef test_of():\n    assert state.OF == 'ref'\n"
            )
            repo.commit("ref")
            repo.write("state.py", "OF = 'checkout'\n")
            result = subprocess.run(
                ["bash", SCRIPT],
                cwd=repo.root,
                env={
                    **{
                        key: value
                        for key, value in os.environ.items()
                        if key not in OUTER and not key.startswith("GIT_")
                    },
                    "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1",
                    "PYTHON": sys.executable,
                    "ref": "HEAD",
                    "test": TEST,
                },
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
