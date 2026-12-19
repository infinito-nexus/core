from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-stalwart.test_onion_route"
)
_route_expr_from_task = _unit._route_expr_from_task


class TestOutboundStrategyExpression(unittest.TestCase):
    def setUp(self):
        self.expr = _route_expr_from_task()

    def test_local_is_evaluated_before_onion(self):
        """A local .onion address must be delivered locally, not relayed out."""
        self.assertIn("is_local_domain", self.expr["match"]["0"]["if"])
        self.assertIn("ends_with", self.expr["match"]["1"]["if"])


if __name__ == "__main__":
    unittest.main()
