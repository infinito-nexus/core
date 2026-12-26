# covers: utils/legal/pages/catalog.py
from __future__ import annotations

import unittest

from babel.messages.catalog import Catalog

from utils.legal.pages.catalog import incomplete


class TestIncomplete(unittest.TestCase):
    def test_missing_fuzzy_and_empty_entries_are_named(self):
        source = {"a": "Alpha", "b": "Beta", "c": "Gamma", "d": "Delta"}
        catalog = Catalog(locale="de", domain="legal")
        catalog.add("Alpha", "Alpha-de", context="legal:a")
        catalog.add("Beta", "Beta-de", context="legal:b", flags=("fuzzy",))
        catalog.add("Gamma", "", context="legal:c")
        self.assertEqual(
            incomplete(source, catalog, "legal"),
            ["b: fuzzy", "c: empty", "d: missing"],
        )

    def test_changed_english_source_counts_as_missing(self):
        catalog = Catalog(locale="de", domain="legal")
        catalog.add("Old", "Alt", context="legal:a")
        self.assertEqual(incomplete({"a": "New"}, catalog, "legal"), ["a: missing"])


if __name__ == "__main__":
    unittest.main()
