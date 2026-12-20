# covers: utils/tests/pytest/passes.py
from __future__ import annotations

import unittest
from types import SimpleNamespace

from utils.tests.pytest.passes import teardowns_by_node


class TestTeardownIndex(unittest.TestCase):
    def test_teardowns_are_grouped_by_node_in_order(self) -> None:
        reports = [
            SimpleNamespace(when="setup", nodeid="a"),
            SimpleNamespace(when="teardown", nodeid="a", tag=1),
            SimpleNamespace(when="teardown", nodeid="b", tag=2),
            SimpleNamespace(when="teardown", nodeid="a", tag=3),
        ]

        grouped = teardowns_by_node(reports)

        self.assertEqual([r.tag for r in grouped["a"]], [1, 3])
        self.assertEqual([r.tag for r in grouped["b"]], [2])
        self.assertNotIn("c", grouped)


if __name__ == "__main__":
    unittest.main()
