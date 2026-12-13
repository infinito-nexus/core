from __future__ import annotations

import importlib
import subprocess
import sys
import unittest
from pathlib import Path

_unit = importlib.import_module(
    "tests.unit.python.cli.contributing.pull_request.test_body"
)
MESSAGE_BLOCK = _unit.MESSAGE_BLOCK
SCORE_TABLE = _unit.SCORE_TABLE

SCORE_ARGS = (
    "--fix",
    "92",
    "--break",
    "3",
    "--efficiency",
    "-",
    "--speed",
    "-",
    "--security",
    "100",
    "--critical",
    "0",
)
SCORE_SCRIPT = (
    Path.home() / ".claude" / "skills" / "kvb-check-score" / "scripts" / "score.py"
)


class TestScoreBlock(unittest.TestCase):
    @unittest.skipUnless(
        SCORE_SCRIPT.is_file(), "kvb-check-score is not installed on this host"
    )
    def test_the_commit_message_form_is_unchanged(self) -> None:
        def score(layout: str) -> str:
            return subprocess.run(
                [sys.executable, str(SCORE_SCRIPT), *SCORE_ARGS, layout],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.rstrip("\n")

        self.assertEqual(score("--message-block"), MESSAGE_BLOCK)
        self.assertEqual(score("--table"), SCORE_TABLE)


if __name__ == "__main__":
    unittest.main()
