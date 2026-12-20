import importlib
import unittest

from plugins.filter.libretranslate_store import ENGINE
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_unit = importlib.import_module("tests.unit.python.utils.storage.test_constrained")
_ENGINE = _unit._ENGINE


class TestLibretranslateSelection(unittest.TestCase):
    def test_the_engine_hands_its_selection_its_own_records(self) -> None:
        variables = load_yaml(
            str(PROJECT_ROOT / "roles" / _ENGINE / ROLE_FILE_VARS_MAIN)
        )
        self.assertEqual(variables["application_id"], ENGINE)


if __name__ == "__main__":
    unittest.main()
