from __future__ import annotations

import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, iter_project_files
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.services.registry import GROUP_GATED_CONSTANTS


class TestExplicitTruth(unittest.TestCase):
    def test_every_registered_constant_is_defined_in_group_vars(self):
        group_vars = PROJECT_ROOT / "group_vars" / "all"
        defined = {
            key
            for path in iter_project_files(extensions=(".yml",))
            if Path(path).parent == group_vars
            for key in load_yaml_any(path)
        }
        for constant in GROUP_GATED_CONSTANTS:
            with self.subTest(constant=constant):
                self.assertIn(constant, defined)


if __name__ == "__main__":
    unittest.main()
