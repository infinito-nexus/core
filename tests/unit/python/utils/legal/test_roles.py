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

_REPO = "acme/app"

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

    def test_every_service_of_the_ai_must_exist_in_the_role(self):
        (self.role / ROLE_FILE_META_LEGAL).write_text(
            _SILENT.replace(
                "{interaction: false, synthetic: false, models: none}",
                "{interaction: true, synthetic: false, models: provider, "
                "service: [gate, panel]}",
            ),
            encoding="utf-8",
        )
        services = self.role / ROLE_FILE_META_SERVICES
        services.write_text("gate: {enabled: true}\n", encoding="utf-8")
        problems = declaration_problems(self.role, VOCABULARY)
        self.assertEqual(len(problems), 1)
        self.assertIn("ai.service: `panel` is not in", problems[0])

    def test_the_direct_way_of_the_ai_must_exist_in_the_role(self):
        (self.role / ROLE_FILE_META_LEGAL).write_text(
            _SILENT.replace(
                "{interaction: false, synthetic: false, models: none}",
                "{interaction: true, synthetic: false, models: provider, "
                "service: gate, direct: demo.bridge}",
            ),
            encoding="utf-8",
        )
        services = self.role / ROLE_FILE_META_SERVICES
        for demo, problems in (
            ("demo: {bridge: {enabled: true, url: 'https://api.acme.example'}}", 0),
            ("demo: {bridge: {enabled: true}}", 1),
            ("demo: {bridge: true}", 1),
            ("demo: {}", 1),
            ("other: {}", 1),
        ):
            with self.subTest(demo=demo):
                services.write_text(f"gate: {{enabled: true}}\n{demo}\n", "utf-8")
                found = declaration_problems(self.role, VOCABULARY)
                self.assertEqual(len(found), problems, found)
                self.assertTrue(all("ai.direct: `demo.bridge`" in p for p in found))

    def test_the_days_of_a_retention_must_stand_in_the_role(self):
        (self.role / ROLE_FILE_META_LEGAL).write_text(
            _SILENT.replace(
                "processing: []",
                "processing:\n"
                "  - purpose: account\n"
                "    data: [identity]\n"
                "    basis: contract\n"
                "    retention: {days: demo.kept}\n"
                "    recipients: []\n"
                "    evidence: roles/web-app-demo/README.md",
            ),
            encoding="utf-8",
        )
        services = self.role / ROLE_FILE_META_SERVICES
        for demo, problems in (
            ("demo: {kept: 30}", 0),
            ("demo: {kept: soon}", 1),
            ("demo: {}", 1),
            ("other: {}", 1),
        ):
            with self.subTest(demo=demo):
                services.write_text(f"{demo}\n", "utf-8")
                found = declaration_problems(self.role, VOCABULARY)
                self.assertEqual(len(found), problems, found)
                self.assertTrue(all("services.demo.kept" in p for p in found))


class TestScriptRoute(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.role = Path(scratch.name) / "web-app-demo"
        (self.role / "meta").mkdir(parents=True)
        (self.role / "templates").mkdir()
        (self.role / ROLE_FILE_META_SERVER).write_text("{}\n", encoding="utf-8")
        (self.role / ROLE_FILE_META_LEGAL).write_text(
            _SILENT + "native_entry: {route: script, reason: no footer}\n",
            encoding="utf-8",
        )

    def _script(self, text: str) -> None:
        (self.role / "templates" / "javascript.js.j2").write_text(text, "utf-8")

    def _refused(self) -> bool:
        problems = declaration_problems(self.role, VOCABULARY)
        return any("`script` needs" in problem for problem in problems)

    def test_a_role_without_a_script_may_not_claim_one(self):
        self.assertTrue(self._refused())

    def test_a_script_for_something_else_writes_no_entry(self):
        self._script("document.title = 'demo';\n")
        self.assertTrue(self._refused())

    def test_a_script_that_writes_the_entry_is_accepted(self):
        for source in (
            "a.href = {{ service_provider.legal.imprint | to_json }};\n",
            "{% for e in service_provider.legal | legal_entry_links(d) %}{% endfor %}",
        ):
            with self.subTest(source=source):
                self._script(source)
                self.assertEqual(declaration_problems(self.role, VOCABULARY), [])


class TestMovingLinks(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.role = Path(scratch.name) / "web-app-demo"
        (self.role / "meta").mkdir(parents=True)

    def _refused(self, link: str) -> bool:
        (self.role / ROLE_FILE_META_LEGAL).write_text(
            _SILENT.replace(
                "external_hosts: []",
                "external_hosts: [{host: api.example.org, purpose: account, "
                f"country: DE, evidence: 'Read in {link}'}}]",
            ),
            encoding="utf-8",
        )
        problems = declaration_problems(self.role, VOCABULARY)
        return any("moving name" in problem for problem in problems)

    def test_a_link_that_follows_a_branch_is_refused(self):
        for link in (
            f"https://github.com/{_REPO}/blob/main/session.py",
            f"https://github.com/{_REPO}/tree/develop/src",
            f"https://gitlab.com/{_REPO}/-/blob/master/session.rb",
            f"https://raw.githubusercontent.com/{_REPO}/master/session.py",
            f"https://raw.githubusercontent.com/{_REPO}/refs/heads/dev/a.py",
            f"https://github.com/{_REPO}",
            "https://docs.example.org/server/latest/config.html",
            "https://docs.example.org/en/stable/ref/",
        ):
            with self.subTest(link=link):
                self.assertTrue(self._refused(link))

    def test_a_link_that_holds_a_version_is_accepted(self):
        for link in (
            f"https://github.com/{_REPO}/blob/v1.4.0/src/main/session.py",
            f"https://raw.githubusercontent.com/{_REPO}/refs/tags/1.4.0/a.py",
            f"https://github.com/{_REPO}/blob/0123abc/a.py",
            "https://docs.example.org/1.4/config.html",
            "https://provider.example.org/privacy/",
        ):
            with self.subTest(link=link):
                self.assertFalse(self._refused(link))

    def test_a_branch_the_role_itself_deploys_is_its_version(self):
        (self.role / ROLE_FILE_META_SERVICES).write_text(
            "app: {ref: main}\n", encoding="utf-8"
        )
        self.assertFalse(
            self._refused(f"https://github.com/{_REPO}/blob/main/session.py")
        )
        self.assertTrue(
            self._refused(f"https://github.com/{_REPO}/blob/master/session.py")
        )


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
