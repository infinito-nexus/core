# covers: utils/licensing/change_date.py
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

from utils.licensing.change_date import due, read, stamp


class TestChangeDate(unittest.TestCase):
    def test_due_adds_four_years(self) -> None:
        self.assertEqual(due(date(2026, 12, 21)), date(2030, 12, 21))

    def test_due_maps_a_lost_leap_day_to_the_28th(self) -> None:
        self.assertEqual(due(date(2096, 2, 29)), date(2100, 2, 28))

    def test_read_refuses_a_text_without_exactly_one_date(self) -> None:
        with self.assertRaises(ValueError):
            read("Licensor: someone\n")
        with self.assertRaises(ValueError):
            read("Change Date: 2030-01-01\nChange Date: 2031-01-01\n")

    def test_stamp_rewrites_only_the_change_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "LICENSE.md"
            path.write_text("A\nChange Date: 2000-01-01\nB\n", encoding="utf-8")
            self.assertTrue(stamp(path, date(2026, 12, 21)))
            with path.open(encoding="utf-8") as handle:
                stamped = handle.read()
            self.assertEqual(stamped, "A\nChange Date: 2030-12-21\nB\n")
            self.assertFalse(stamp(path, date(2026, 12, 21)))


if __name__ == "__main__":
    unittest.main()
