# covers: tests/unit/python/utils/legal/_fixtures.py utils/legal/roles.py utils/legal/vocabulary.py utils/roles/mapping.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.unit.python.utils.legal._fixtures import VOCABULARY
from utils.legal.roles import declaration_problems
from utils.legal.vocabulary import consent_categories, load_vocabulary
from utils.roles.mapping import (
    ROLE_FILE_META_LEGAL,
    ROLE_FILE_META_SERVER,
    ROLE_FILE_META_SERVICES,
)

_SILENT = """\
processing: []
storage: []
external_hosts: []
ai: {interaction: false, synthetic: false, models: none}
publishes_user_content: false
"""

_VOCABULARY = """\
purposes: [account]
data: [identity]
bases: [contract]
retention: [session]
storage_kinds: [cookie]
parties: [instance]
ai_models: [none]
routes: [none]
statistics_levels: [none]
safeguards: [adequacy]
eea: [DE]
cookie_categories:
  essential: {consent: false}
  statistics: {consent: true}
"""


class TestDeclarationProblems(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.role = Path(self._tmp.name) / "web-app-demo"
        (self.role / "meta").mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def test_missing_file_is_reported(self):
        self.assertEqual(
            declaration_problems(self.role, VOCABULARY),
            ["web-app-demo: no meta/legal.yml"],
        )

    def test_web_face_comes_from_server_meta(self):
        (self.role / ROLE_FILE_META_LEGAL).write_text(_SILENT, encoding="utf-8")
        (self.role / ROLE_FILE_META_SERVER).write_text("{}\n", encoding="utf-8")
        self.assertEqual(
            declaration_problems(self.role, VOCABULARY),
            [
                (
                    "web-app-demo: native_entry: a role with a web face must "
                    "declare its route"
                )
            ],
        )

    def test_valid_file_without_web_face_passes(self):
        (self.role / ROLE_FILE_META_LEGAL).write_text(_SILENT, encoding="utf-8")
        self.assertEqual(declaration_problems(self.role, VOCABULARY), [])

    def test_the_service_of_the_ai_must_exist_in_the_role(self):
        (self.role / ROLE_FILE_META_LEGAL).write_text(
            _SILENT.replace(
                "{interaction: false, synthetic: false, models: none}",
                "{interaction: true, synthetic: false, models: provider, service: gate}",
            ),
            encoding="utf-8",
        )
        services = self.role / ROLE_FILE_META_SERVICES
        services.write_text("other: {enabled: true}\n", encoding="utf-8")
        self.assertEqual(len(declaration_problems(self.role, VOCABULARY)), 1)
        services.write_text("gate: {enabled: true}\n", encoding="utf-8")
        self.assertEqual(declaration_problems(self.role, VOCABULARY), [])


class TestLoadVocabulary(unittest.TestCase):
    def test_lists_become_sets_and_categories_carry_consent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "roles" / "web-svc-legal" / "files" / "vocabulary.yml"
            path.parent.mkdir(parents=True)
            path.write_text(_VOCABULARY, encoding="utf-8")
            vocabulary = load_vocabulary(Path(tmp))
        self.assertEqual(vocabulary["purposes"], frozenset({"account"}))
        self.assertEqual(
            vocabulary["cookie_categories"], {"essential": False, "statistics": True}
        )
        self.assertEqual(consent_categories(vocabulary), frozenset({"statistics"}))


if __name__ == "__main__":
    unittest.main()
