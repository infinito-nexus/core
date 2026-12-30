# covers: scripts/github/resolve/tested_tree.sh cli/meta/ci/tested_tree/__main__.py
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "scripts" / "github" / "resolve" / "tested_tree.sh"
GH_STUB = Path(__file__).parent / "fixtures" / "silent_gh.sh"
COMMIT = "c" * 40


class TestTestedTree(unittest.TestCase):
    def test_a_silent_github_ends_green_and_hands_over_the_reason_alone(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            (tmp / "gh").symlink_to(GH_STUB)
            log, output = tmp / "gh.log", tmp / "output"
            output.touch()
            done = subprocess.run(
                ["bash", str(SCRIPT)],
                cwd=PROJECT_ROOT,
                env={
                    "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                    "BEFORE": "b" * 40,
                    "INFINITO_DISTROS": "arch debian",
                    "GITHUB_REPOSITORY": "Acme/core",
                    "GITHUB_SHA": COMMIT,
                    "GITHUB_OUTPUT": str(output),
                    "STUB_LOG": str(log),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            calls = log.read_text().splitlines()  # nocheck: cache-read  stub call log
            text = output.read_text()  # nocheck: cache-read  tempdir step output
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls, [f"api repos/Acme/core/commits/{COMMIT}/pulls"])
        self.assertEqual([line.split("=")[0] for line in text.splitlines()], ["reason"])


if __name__ == "__main__":
    unittest.main()
