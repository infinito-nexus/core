import importlib
import unittest

from utils.roles.mapping import ROLE_FILE_META_VOLUMES, ROLE_FILE_VARS_MAIN

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-atmo.meta.test_contract"
)
_yaml = _unit._yaml


class TestVolumesContract(unittest.TestCase):
    def setUp(self):
        self.volumes = _yaml(ROLE_FILE_META_VOLUMES)
        self.vars = _yaml(ROLE_FILE_VARS_MAIN)

    def test_aggregator_cache_lives_in_a_role_local_volume(self):
        data = self.volumes["data"]
        self.assertEqual(
            data["mounts"], [{"service": "atmo", "target": self.vars["ATMO_DATA_DIR"]}]
        )


if __name__ == "__main__":
    unittest.main()
