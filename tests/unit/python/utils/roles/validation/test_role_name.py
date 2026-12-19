# covers: utils/roles/categories.py
from __future__ import annotations

import unittest

from utils.roles.categories import role_name_error


class TestRoleNameError(unittest.TestCase):
    def test_category_names_are_valid(self):
        for name in ("web-app-quality-check", "svc-db-postgres", "web-app-cst-cosmos"):
            with self.subTest(name=name):
                self.assertIsNone(role_name_error(name))

    def test_a_name_without_category_is_refused(self):
        for name in ("quality-check", "landing", "cst-cosmos"):
            with self.subTest(name=name):
                self.assertIsNotNone(role_name_error(name))

    def test_a_bare_category_has_no_entity(self):
        for name in ("web-app", "web-app-"):
            with self.subTest(name=name):
                self.assertIsNotNone(role_name_error(name))

    def test_a_name_breaking_the_convention_is_refused(self):
        for name in ("web-app-Demo", "web-app-a_b_c", "web-app-demo_", "web app"):
            with self.subTest(name=name):
                self.assertIsNotNone(role_name_error(name))


if __name__ == "__main__":
    unittest.main()
