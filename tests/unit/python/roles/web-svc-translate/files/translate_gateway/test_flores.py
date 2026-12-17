# covers: roles/web-svc-translate/** tests/unit/*/roles/web-svc-translate/** utils/** group_vars/** plugins/** library/** templates/** roles/svc-ai-s1/files/python/infinito_decider/__init__.py roles/svc-ai-s1/files/python/infinito_decider/history.py roles/svc-ai-s1/files/python/infinito_decider/judge.py roles/svc-ai-s1/files/python/infinito_decider/sampling.py
"""The ISO 639-1 to FLORES-200 boundary NLLB-200 is reached across."""

from __future__ import annotations

import unittest

from . import FLORES

NORWEGIAN = frozenset({"nb", "no"})


class CoverageTestCase(unittest.TestCase):
    def test_every_mapped_code_is_one_the_model_carries(self) -> None:
        unknown = sorted(set(FLORES.ISO_TO_FLORES.values()) - FLORES.SERVED)

        self.assertEqual(unknown, [])

    def test_no_two_languages_claim_the_same_model_language(self) -> None:
        """A duplicate means one of the two subtags is the wrong variety.

        NLLB ships one individual variety per macrolanguage, so a mistake
        there reads as a working translation into a neighbouring language,
        which is exactly the failure the chat backend produced when it
        answered Belarusian in Polish. Norwegian is the one allowed
        collision: the table carries the macrolanguage and Bokmål as
        separate catalogs and NLLB has one code for both.
        """
        mapped = [
            flores
            for iso, flores in FLORES.ISO_TO_FLORES.items()
            if iso not in NORWEGIAN
        ]

        self.assertEqual(len(mapped), len(set(mapped)))
        self.assertEqual({FLORES.ISO_TO_FLORES[iso] for iso in NORWEGIAN}, {"nob_Latn"})

    def test_the_declared_ceiling_is_a_real_one(self) -> None:
        """Nothing is listed as unserved that the model in fact carries."""
        self.assertNotIn("be", FLORES.UNSERVED)
        self.assertNotIn("am", FLORES.UNSERVED)
        self.assertIn("ab", FLORES.UNSERVED)
        self.assertIn("av", FLORES.UNSERVED)


class CodeTestCase(unittest.TestCase):
    def test_a_served_language_resolves(self) -> None:
        self.assertEqual(FLORES.code("be"), "bel_Cyrl")
        self.assertEqual(FLORES.code("am"), "amh_Ethi")

    def test_a_macrolanguage_resolves_to_the_variety_the_model_ships(self) -> None:
        self.assertEqual(FLORES.code("ar"), "arb_Arab")
        self.assertEqual(FLORES.code("fa"), "pes_Arab")
        self.assertEqual(FLORES.code("ms"), "zsm_Latn")
        self.assertEqual(FLORES.code("mn"), "khk_Cyrl")

    def test_an_unserved_language_fails_loudly_and_names_itself(self) -> None:
        with self.assertRaises(ValueError) as caught:
            FLORES.code("ab")

        self.assertIn("ab", str(caught.exception))


class PairsTestCase(unittest.TestCase):
    def test_the_catalogue_is_both_directions_without_the_identity(self) -> None:
        pairs = FLORES.pairs()

        self.assertIn(("en", "be"), pairs)
        self.assertIn(("be", "en"), pairs)
        self.assertNotIn(("en", "en"), pairs)

    def test_an_unserved_language_is_in_no_pair(self) -> None:
        pairs = FLORES.pairs()

        self.assertNotIn(("en", "ab"), pairs)
        self.assertNotIn(("ab", "en"), pairs)


if __name__ == "__main__":
    unittest.main()
