# covers: cli/contributing/network/address/suggest/__main__.py
"""Unit tests for `cli contributing network address suggest`."""

from __future__ import annotations

import io
import unittest
from unittest.mock import patch

import cli.contributing.network.address.suggest.__main__ as netsuggest


class TestNetworksSuggest(unittest.TestCase):
    def _run(self, argv: list[str], indexes):
        with (
            patch.object(netsuggest, "iter_indexes", return_value=iter(indexes)),
            patch.object(netsuggest, "role_index_pool", return_value="10.192.0.0/12"),
        ):
            buf_out = io.StringIO()
            buf_err = io.StringIO()
            with patch("sys.stdout", buf_out), patch("sys.stderr", buf_err):
                rc = netsuggest.main(argv)
        return rc, buf_out.getvalue(), buf_err.getvalue()

    def test_clients_to_prefix_thresholds(self):
        self.assertEqual(netsuggest.smallest_prefix(14), 28)
        self.assertEqual(netsuggest.smallest_prefix(30), 27)
        self.assertEqual(netsuggest.smallest_prefix(254), 24)

    def test_more_clients_than_one_slot_exits(self):
        with self.assertRaises(SystemExit):
            netsuggest.smallest_prefix(255)

    def test_gap_first(self):
        rc, out, _ = self._run(
            ["--clients", "254", "--count", "2"], [("a", 0), ("b", 2)]
        )
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines(), ["index: 1", "index: 3"])

    def test_a_small_network_names_its_prefix(self):
        _, out, _ = self._run(["--clients", "14", "--count", "1"], [("a", 0)])
        self.assertEqual(out.strip(), "index: 1  prefixlen: 28")

    def test_a_full_pool_exits(self):
        with self.assertRaises(SystemExit):
            netsuggest.suggest_indexes(2, {0, 1, 2}, 4)


if __name__ == "__main__":
    unittest.main()
