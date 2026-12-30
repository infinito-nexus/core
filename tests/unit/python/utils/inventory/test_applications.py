# covers: utils/inventory/applications.py
from __future__ import annotations

import unittest

from utils.inventory.applications import application_maps


class ApplicationMapsTests(unittest.TestCase):
    def test_a_mapping_is_found_at_the_top_and_below_a_group_and_a_host(self) -> None:
        document = {
            "applications": {"a": {}},
            "all": {
                "vars": {"applications": {"b": {}}},
                "hosts": {"server": {"applications": {"c": {}}}},
            },
        }
        self.assertEqual(
            list(application_maps(document)), [{"a": {}}, {"b": {}}, {"c": {}}]
        )

    def test_a_key_of_that_name_inside_an_application_is_no_further_mapping(
        self,
    ) -> None:
        document = {"applications": {"a": {"applications": {"x": {}}}}}
        self.assertEqual(list(application_maps(document)), [document["applications"]])

    def test_other_shapes_hold_none(self) -> None:
        for document in (None, "text", ["applications"], {"applications": "text"}):
            with self.subTest(document=document):
                self.assertEqual(list(application_maps(document)), [])


if __name__ == "__main__":
    unittest.main()
