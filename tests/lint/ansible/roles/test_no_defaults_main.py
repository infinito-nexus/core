from __future__ import annotations

import unittest
from pathlib import Path

from utils.cache import ROLES_DIR
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_DEFAULTS_MAIN

BASELINE = Path(__file__).with_name("defaults_main_baseline.yml")


def _roles_with_defaults() -> set[str]:
    return {
        path.name
        for path in ROLES_DIR.iterdir()
        if (path / ROLE_FILE_DEFAULTS_MAIN).is_file()
    }


class TestNoDefaultsMain(unittest.TestCase):
    def setUp(self):
        self.baseline = set(load_yaml(str(BASELINE))["roles"])
        self.present = _roles_with_defaults()

    def test_no_role_outside_the_baseline_has_defaults(self):
        added = sorted(self.present - self.baseline)
        self.assertEqual(
            added,
            [],
            "move these settings to meta/services.yml and read them in vars/main.yml",
        )

    def test_the_baseline_names_only_roles_that_still_have_defaults(self):
        gone = sorted(self.baseline - self.present)
        self.assertEqual(
            gone,
            [],
            f"remove these roles from {BASELINE.name}; the baseline may only shrink",
        )


if __name__ == "__main__":
    unittest.main()
