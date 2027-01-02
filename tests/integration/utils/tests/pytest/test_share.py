# covers: utils/tests/pytest/share.py
"""Three real runs, each with its share and two workers, run every test once."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

FILES = 12
_PASSED = re.compile(r"^PASSED \S+::(\w+)$", re.MULTILINE)


def _run(folder: Path, share: str) -> list[str]:
    """
    Args:
        folder: the folder with the sample tests.
        share: the share to run.

    Returns:
        The names of the tests that passed.
    """
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(folder),
            "-q",
            "-rp",
            "-n",
            "2",
            "--dist",
            "loadscope",
            "-p",
            "utils.tests.pytest.share",
            "-p",
            "no:cacheprovider",
            f"--share={share}",
        ],
        cwd=folder,
        env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT)},
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return _PASSED.findall(done.stdout)


class TestShareRun(unittest.TestCase):
    def test_three_machines_run_every_test_once(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            for number in range(FILES):
                (folder / f"test_sample_{number}.py").write_text(
                    f"def test_case_{number}():\n    pass\n"
                )
            ran = [
                case for share in ("1/3", "2/3", "3/3") for case in _run(folder, share)
            ]
        self.assertEqual(
            sorted(f"test_case_{number}" for number in range(FILES)), sorted(ran)
        )


if __name__ == "__main__":
    unittest.main()
