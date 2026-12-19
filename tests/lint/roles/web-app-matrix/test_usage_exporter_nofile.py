from __future__ import annotations

import importlib
import unittest

from utils.cache.yaml import load_yaml

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-matrix.test_usage_exporter_nofile"
)
_ADDON = _unit._ADDON
_UWSGI_GEVENT_CORES = 1000
_FD_SLOT_BYTES = 8
_TABLE_BUDGET_BYTES = 16 * 1024 * 1024


class TestUsageExporterNofile(unittest.TestCase):
    def test_the_cap_fits_the_gevent_cores_and_a_small_table(self) -> None:
        nofile = load_yaml(_ADDON)["config"]["nofile"]
        self.assertIsInstance(nofile, int)
        self.assertGreaterEqual(
            nofile,
            _UWSGI_GEVENT_CORES,
            "below uwsgi's gevent = 1000 the exporter silently drops async cores",
        )
        self.assertLessEqual(
            nofile * _FD_SLOT_BYTES,
            _TABLE_BUDGET_BYTES,
            "the cap no longer bounds uwsgi's per-fd router table",
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
