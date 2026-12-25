# covers: tests/unit/python/utils/legal/_fixtures.py utils/legal/consent.py
from __future__ import annotations

import unittest

from tests.unit.python.utils.legal._fixtures import VOCABULARY, silent
from utils.legal.consent import consent_storage


def _cookie(name, category, kind):
    return {
        "name": name,
        "kind": kind,
        "purpose": "statistics",
        "category": category,
        "lifetime": "months_13",
        "party": "instance",
        "evidence": "x",
    }


class TestConsentStorage(unittest.TestCase):
    def test_only_cookies_of_consent_categories_are_removable(self):
        tracker = silent()
        tracker["storage"] = [
            _cookie("_pk_id.*", "statistics", "cookie"),
            _cookie("MATOMO_SESSID", "essential", "cookie"),
            _cookie("_pk_store", "statistics", "local_storage"),
        ]
        other = silent()
        other["storage"] = [_cookie("_pk_id.*", "statistics", "cookie")]
        self.assertEqual(
            consent_storage({"a": tracker, "b": other}, VOCABULARY), ["_pk_id.*"]
        )


if __name__ == "__main__":
    unittest.main()
