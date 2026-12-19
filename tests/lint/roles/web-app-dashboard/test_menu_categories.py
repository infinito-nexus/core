from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-dashboard.test_menu_categories"
)
TREE = _unit.TREE
_walk = _unit._walk


class TestMenuCategories(unittest.TestCase):
    def test_every_folder_has_a_description_and_an_icon(self):  # nocheck: test.text-presence -- walks the parsed menu YAML tree  # fmt: skip
        offenders = [
            path
            for path, entry in _walk(TREE, "")
            if not (
                isinstance(entry.get("description"), str)
                and entry["description"].strip()
            )
            or not (
                isinstance(entry.get("icon"), str) and entry["icon"].startswith("fa")
            )
        ]

        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
