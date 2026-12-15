from __future__ import annotations

import unittest

from tests.utils.make_target import run_target


class TestStatus(unittest.TestCase):
    def test_the_make_targets_run_the_cache_cli(self) -> None:
        for target, module in (
            ("cache-evict", "cli.meta.cache.evict"),
            ("cache-status", "cli.meta.cache.status"),
        ):
            with self.subTest(target=target):
                done, calls = run_target(target, (), (), {})
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(calls, [f"python -m {module}"])


if __name__ == "__main__":
    unittest.main()
