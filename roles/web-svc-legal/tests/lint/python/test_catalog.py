from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.i18n.catalog import catalog_path, read_catalog
from utils.legal.pages.catalog import incomplete
from utils.legal.pages.render import LANGUAGES
from utils.legal.vocabulary import load_vocabulary

ROLE = PROJECT_ROOT / "roles" / "web-svc-legal"
DOMAIN = "legal"
TERM_PREFIXES = {
    "purposes": "purpose",
    "data": "data",
    "bases": "basis",
    "retention": "retention",
    "storage_kinds": "kind",
    "parties": "party",
    "ai_models": "models",
    "safeguards": "safeguard",
    "statistics_levels": "level",
}


def _source() -> dict[str, str]:
    return load_yaml(ROLE / "locale" / f"{DOMAIN}.yml")


class TestLegalCatalog(unittest.TestCase):
    def test_every_shipped_language_translates_every_block(self) -> None:
        for code in LANGUAGES[1:]:
            with self.subTest(language=code):
                catalog = read_catalog(catalog_path(ROLE, code, DOMAIN))
                self.assertEqual(incomplete(_source(), catalog, DOMAIN), [])

    def test_every_vocabulary_key_has_a_text_block(self) -> None:
        vocabulary = load_vocabulary(PROJECT_ROOT)
        wanted = {
            f"{prefix}_{key}"
            for name, prefix in TERM_PREFIXES.items()
            for key in vocabulary[name]
        } | {f"category_{key}" for key in vocabulary["cookie_categories"]}
        self.assertEqual(sorted(wanted - set(_source())), [])

    def test_register_names_only_existing_blocks(self) -> None:
        register = load_yaml_any(str(ROLE / "files" / "register.yml")) or {}
        self.assertEqual(sorted(set(register) - set(_source())), [])


if __name__ == "__main__":
    unittest.main()
