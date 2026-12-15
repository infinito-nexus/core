from __future__ import annotations

import unittest

from tests.utils.make_target import run_target

UNKNOWN = "000000000000-abcdef"


class TestMakeWiring(unittest.TestCase):
    def test_the_release_target_needs_a_job_and_runs_the_release(self) -> None:
        done, calls = run_target("runner-release", (), (), {})
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("usage: make runner-release job=<id>", done.stdout)
        self.assertEqual(calls, [])
        done, calls = run_target("runner-release", (f"job={UNKNOWN}",), (), {})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            calls, [f"python -m cli.administration.deploy.pool.release {UNKNOWN}"]
        )

    def test_the_status_target_runs_the_status(self) -> None:
        done, calls = run_target("runner-status", (), (), {})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls, ["python -m cli.administration.deploy.pool.status"])


if __name__ == "__main__":
    unittest.main()
