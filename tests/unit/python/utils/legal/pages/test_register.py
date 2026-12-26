# covers: utils/legal/pages/register.py
from __future__ import annotations

import unittest

from utils.legal.pages.register import digest, entry, released, unchecked

TEXTS = {
    "en": {"imprint_title": "Imprint", "draft_notice": "Draft", "dir": "ltr"},
    "de": {"imprint_title": "Impressum", "draft_notice": "Entwurf", "dir": "ltr"},
}


class TestRegister(unittest.TestCase):
    def test_entry_records_one_digest_per_language(self):
        recorded = entry("imprint_title", TEXTS, "2026-12-20")["digests"]
        self.assertEqual(sorted(recorded), ["de", "en"])
        self.assertNotEqual(recorded["en"], recorded["de"])
        self.assertEqual(recorded["en"], digest("Imprint"))

    def test_unrecorded_block_is_unchecked(self):
        self.assertEqual(unchecked({"imprint_title"}, TEXTS, {}), {"imprint_title"})

    def test_recorded_wording_is_checked(self):
        register = {"imprint_title": entry("imprint_title", TEXTS, "2026-12-20")}
        self.assertEqual(unchecked({"imprint_title"}, TEXTS, register), frozenset())

    def test_changed_translation_needs_a_new_check(self):
        register = {"imprint_title": entry("imprint_title", TEXTS, "2026-12-20")}
        changed = {**TEXTS, "de": {**TEXTS["de"], "imprint_title": "Anbieterkennung"}}
        self.assertEqual(
            unchecked({"imprint_title"}, changed, register), {"imprint_title"}
        )

    def test_entry_without_date_counts_as_unchecked(self):
        register = {
            "imprint_title": {**entry("imprint_title", TEXTS, "x"), "checked": ""}
        }
        self.assertEqual(
            unchecked({"imprint_title"}, TEXTS, register), {"imprint_title"}
        )

    def test_released_ignores_the_chrome_and_needs_every_block(self):
        texts = {
            lang: {k: v for k, v in words.items() if k != "dir"}
            for lang, words in TEXTS.items()
        }
        self.assertFalse(released(texts, {}))
        register = {"imprint_title": entry("imprint_title", texts, "2026-12-20")}
        self.assertTrue(released(texts, register))


if __name__ == "__main__":
    unittest.main()
