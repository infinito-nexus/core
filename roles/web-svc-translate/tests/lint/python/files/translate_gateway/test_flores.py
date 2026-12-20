"""The ISO 639-1 to FLORES-200 boundary NLLB-200 is reached across."""

from __future__ import annotations

import importlib
import re
import unicodedata
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml

_unit = importlib.import_module(
    "roles.web-svc-translate.tests.unit.python.files.translate_gateway.test_flores"
)
FLORES = _unit.FLORES

LETTER = re.compile(r"[^\W\d_]", re.UNICODE)

SCRIPTS = {
    "ARABIC": "Arab",
    "ARMENIAN": "Armn",
    "BENGALI": "Beng",
    "CYRILLIC": "Cyrl",
    "DEVANAGARI": "Deva",
    "ETHIOPIC": "Ethi",
    "GEORGIAN": "Geor",
    "GREEK": "Grek",
    "GUJARATI": "Gujr",
    "GURMUKHI": "Guru",
    "HANGUL": "Hang",
    "HEBREW": "Hebr",
    "KANNADA": "Knda",
    "KHMER": "Khmr",
    "LAO": "Laoo",
    "LATIN": "Latn",
    "MALAYALAM": "Mlym",
    "MYANMAR": "Mymr",
    "ORIYA": "Orya",
    "SINHALA": "Sinh",
    "TAMIL": "Taml",
    "TELUGU": "Telu",
    "THAI": "Thai",
    "TIBETAN": "Tibt",
}

HAN_SCRIPTED = frozenset({"ja", "zh"})


def endonym_script(native: str) -> str | None:
    """Return the ISO 15924 script the majority of this endonym is written in.

    The script of a letter rather than its codepoint range, the same evidence
    ``utils.i18n.languages`` reads to tell a Latin table entry from a
    non-Latin one.

    Args:
        native: the endonym as ``meta/languages.yml`` records it.
    """
    tally: dict[str, int] = {}
    for char in native:
        if not LETTER.match(char):
            continue
        name = unicodedata.name(char, "")
        for prefix, script in SCRIPTS.items():
            if name.startswith(prefix):
                tally[script] = tally.get(script, 0) + 1
                break
    if not tally:
        return None
    return max(tally.items(), key=lambda entry: entry[1])[0]


def languages() -> dict[str, dict]:
    return load_yaml(PROJECT_ROOT / "meta" / "languages.yml")


class CoverageTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.languages = languages()

    def test_the_table_accounts_for_every_language_of_the_repository(self) -> None:
        """Mapped plus unserved is the table, exactly: no gap, no overlap."""
        self.assertEqual(
            set(FLORES.ISO_TO_FLORES) | FLORES.UNSERVED, set(self.languages)
        )
        self.assertEqual(set(FLORES.ISO_TO_FLORES) & FLORES.UNSERVED, set())


class ScriptTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.languages = languages()

    def test_every_script_suffix_agrees_with_the_endonym(self) -> None:
        """The endonym is the evidence for the script half of the code.

        Japanese and Chinese are excluded because their endonyms are written
        in Han ideographs, which cannot tell ``Jpan`` from ``Hans`` from
        ``Hant``; the subtag decides those and there is nothing to check
        them against here.
        """
        for iso, flores in sorted(FLORES.ISO_TO_FLORES.items()):
            if iso in HAN_SCRIPTED:
                continue
            native = str(self.languages[iso].get("native", ""))
            derived = endonym_script(native)
            if derived is None:
                continue
            with self.subTest(iso=iso, native=native):
                self.assertEqual(flores.split("_")[1], derived)


if __name__ == "__main__":
    unittest.main()
