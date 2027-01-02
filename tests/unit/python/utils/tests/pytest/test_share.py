# covers: utils/tests/pytest/share.py
"""``utils.tests.pytest.share`` splits a suite so that no test is lost or run twice."""

from __future__ import annotations

import unittest
from itertools import chain
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from utils.tests.pytest.share import pytest_collection_modifyitems

NODE_IDS = [
    f"tests/a/test_{file}.py::TestCase::test_{case}"
    for file in range(40)
    for case in range(3)
]


def _kept(share: str | None) -> list[str]:
    config = MagicMock()
    config.getoption.return_value = share
    items = [SimpleNamespace(nodeid=nodeid) for nodeid in NODE_IDS]
    pytest_collection_modifyitems(config, items)
    return [item.nodeid for item in items]


class TestShare(unittest.TestCase):
    def test_the_shares_together_run_every_test_once(self) -> None:
        for count in (1, 2, 3):
            with self.subTest(count=count):
                shares = [_kept(f"{number}/{count}") for number in range(1, count + 1)]
                self.assertTrue(all(shares))
                self.assertEqual(sorted(NODE_IDS), sorted(chain.from_iterable(shares)))

    def test_one_file_stays_on_one_machine(self) -> None:
        files = [
            {nodeid.partition("::")[0] for nodeid in _kept(f"{number}/3")}
            for number in (1, 2, 3)
        ]
        self.assertEqual(40, sum(len(share) for share in files))

    def test_without_a_share_everything_runs(self) -> None:
        for share in (None, ""):
            with self.subTest(share=share):
                self.assertEqual(NODE_IDS, _kept(share))

    def test_a_share_that_does_not_exist_ends_the_run(self) -> None:
        for share in ("0/3", "4/3", "1", "1/0", "a/b"):
            with self.subTest(share=share), self.assertRaises(pytest.UsageError):
                _kept(share)


if __name__ == "__main__":
    unittest.main()
