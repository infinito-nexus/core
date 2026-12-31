# covers: utils/dates.py
from __future__ import annotations

import datetime as dt
import unittest

from utils.dates import iso_day


class TestIsoDay(unittest.TestCase):
    def test_a_date_and_its_text_yield_the_day(self) -> None:
        day = dt.date(2030, 6, 15)
        self.assertEqual(day, iso_day(day))
        self.assertEqual(day, iso_day("2030-06-15"))

    def test_what_is_no_day_is_refused(self) -> None:
        cases = {
            "not a timestamp": dt.datetime(2030, 6, 15, tzinfo=dt.UTC),
            "'2030-02-30' is no YYYY-MM-DD date": "2030-02-30",
            "'20300615' is no YYYY-MM-DD date": "20300615",
            "'2030-W24-6' is no YYYY-MM-DD date": "2030-W24-6",
            "is required": None,
            "must be a YYYY-MM-DD date": 2030,
        }
        for expected, value in cases.items():
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, expected),
            ):
                iso_day(value)


if __name__ == "__main__":
    unittest.main()
