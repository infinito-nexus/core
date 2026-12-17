# covers: utils/roles/categories.py
from __future__ import annotations

import unittest

from utils.roles.categories import role_category


class TestRoleCategory(unittest.TestCase):
    def test_the_longest_category_path_wins(self):
        self.assertEqual("web-app", role_category("web-app-notes"))

    def test_an_empty_dash_segment_has_no_category(self):
        for name in ("web-app-", "web-app--notes", "-web-app-notes", "web-"):
            with self.subTest(name=name):
                self.assertEqual("", role_category(name))

    def test_a_bare_category_path_has_no_category(self):
        self.assertEqual("", role_category("web-app"))

    def test_a_name_outside_every_category_has_none(self):
        self.assertEqual("", role_category("notes-example"))


if __name__ == "__main__":
    unittest.main()
