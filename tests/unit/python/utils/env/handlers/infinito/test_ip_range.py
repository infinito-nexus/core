# covers: utils/env/context.py utils/env/handlers/infinito/ip_range.py
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from utils.env.context import EnvBuilder
from utils.env.handlers.infinito import ip_range as handler


class TestUpperHalf(unittest.TestCase):
    def test_primary_subnet(self) -> None:
        self.assertEqual(handler.upper_half("172.30.0.0/24"), "172.30.0.128/25")

    def test_worktree_subnet(self) -> None:
        self.assertEqual(handler.upper_half("172.30.52.0/24"), "172.30.52.128/25")

    def test_a_host_address_is_not_a_subnet(self) -> None:
        with self.assertRaises(ValueError):
            handler.upper_half("172.30.0.10/24")


class TestFinalize(unittest.TestCase):
    def test_follows_the_subnet_in_the_builder(self) -> None:
        eb = EnvBuilder()
        eb.set(handler.SUBNET_KEY, "172.30.7.0/24")
        handler.finalize(eb)
        self.assertEqual(eb.values[handler.KEY], "172.30.7.128/25")

    def test_no_subnet_sets_no_pool(self) -> None:
        eb = EnvBuilder()
        with patch.dict(os.environ, {handler.SUBNET_KEY: ""}):
            handler.finalize(eb)
        self.assertNotIn(handler.KEY, eb.values)


if __name__ == "__main__":
    unittest.main()
