from __future__ import annotations

import unittest

from tests.utils.make_target import run_target


class TestCli(unittest.TestCase):
    def test_the_make_target_runs_the_cli(self) -> None:
        done, calls = run_target("runner-count", (), (), {})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls, ["python -m cli.meta.runner.count"])


if __name__ == "__main__":
    unittest.main()
