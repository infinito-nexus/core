from __future__ import annotations

import unittest

from utils.roles.lifecycle import LIFECYCLES, UNMAINTAINED, services_lifecycle


class TestLifecycleCatalog(unittest.TestCase):
    def test_every_stage_declares_its_fields(self) -> None:
        for stage, entry in LIFECYCLES.items():
            with self.subTest(stage=stage):
                self.assertIsInstance(entry["description"], str)
                self.assertIsInstance(entry["updates"], bool)
                self.assertIn(entry["inventory"], {"ok", "warn", "fail"})

    def test_unmaintained_is_derived_from_the_updates_field(self) -> None:
        self.assertEqual(
            {stage for stage, entry in LIFECYCLES.items() if not entry["updates"]},
            set(UNMAINTAINED),
        )


class TestServicesLifecycle(unittest.TestCase):
    def test_it_reads_the_entry_that_carries_the_field(self) -> None:
        self.assertEqual(
            "eol",
            services_lifecycle({"a": {"image": "x"}, "b": {"lifecycle": "eol"}}),
        )

    def test_it_is_empty_when_no_entry_carries_one(self) -> None:
        self.assertEqual("", services_lifecycle({"a": {"image": "x"}}))

    def test_a_non_mapping_entry_does_not_break_it(self) -> None:
        self.assertEqual("", services_lifecycle({"a": "scalar"}))


if __name__ == "__main__":
    unittest.main()
