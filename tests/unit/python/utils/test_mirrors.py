# covers: utils/mirrors.py
"""A measured order wins over the list of mirrors."""

from __future__ import annotations

import unittest
import unittest.mock

from utils.mirrors import UBUNTU, mirrors_of


class TestMirrorsOf(unittest.TestCase):
    def test_the_order_a_job_measured_wins_over_the_list(self):
        with unittest.mock.patch.dict(
            "os.environ", {UBUNTU: "http://fast.invalid/ http://slow.invalid/"}
        ):
            self.assertEqual(
                ["http://fast.invalid/", "http://slow.invalid/"], mirrors_of(UBUNTU)
            )

    def test_without_an_order_the_list_answers(self):
        with unittest.mock.patch.dict("os.environ", {UBUNTU: ""}):
            self.assertGreaterEqual(len(mirrors_of(UBUNTU)), 2)


if __name__ == "__main__":
    unittest.main()
