# covers: group_vars/all/00_general.yml roles/**
from __future__ import annotations

import unittest

from utils.meta.authors import author_names
from utils.software import SOFTWARE_AUTHOR


class TestAuthorNames(unittest.TestCase):
    def test_the_credited_people_are_listed(self) -> None:
        self.assertIn(SOFTWARE_AUTHOR, author_names())

    def test_the_names_are_sorted_and_unique(self) -> None:
        names = author_names()

        self.assertEqual(list(names), sorted(names))
        self.assertEqual(len(names), len(set(names)))


if __name__ == "__main__":
    unittest.main()
