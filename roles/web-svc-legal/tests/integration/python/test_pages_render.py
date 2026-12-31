from __future__ import annotations

import copy
import html
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from tests.unit.python.utils.legal._fixtures import DOMAINS, INSTANCE, applications
from utils.cache.files import PROJECT_ROOT
from utils.legal.facts import collect
from utils.legal.pages.build import build_pages
from utils.legal.pages.render import render_all
from utils.legal.pages.sources import register, texts
from utils.legal.vocabulary import load_vocabulary

TEMPLATES = PROJECT_ROOT / "roles" / "web-svc-legal" / "templates"
STATISTICS = {"before_consent": "none", "after_consent": "full"}


def _documents(domains, *, popup):
    instance = copy.deepcopy(INSTANCE)
    instance["legal"]["statements"]["accessibility"] = "We aim for WCAG 2.1 AA."
    facts = collect(applications(), ["web-app-gitea", "web-app-chat"], domains, [])
    models = build_pages(
        facts, instance, STATISTICS, load_vocabulary(PROJECT_ROOT)["eea"], popup=popup
    )
    return render_all(models, texts(PROJECT_ROOT), register(PROJECT_ROOT))


def _page(document):
    environment = Environment(
        loader=FileSystemLoader(str(TEMPLATES)),
        undefined=StrictUndefined,
        autoescape=True,
    )
    return environment.get_template("page.html.j2").render(legal_document=document)


class TestPagesWithTheShippedCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.documents = _documents(DOMAINS, popup=True)

    def test_every_block_a_page_uses_exists_in_the_catalog(self):
        self.assertEqual(
            list(self.documents),
            ["imprint", "privacy", "cookies", "ai", "licences", "accessibility"],
        )

    def test_the_catalog_has_the_words_for_an_instance_without_the_window(self):
        unasked = _documents(DOMAINS, popup=False)["cookies"]
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                said, asked = (
                    documents[lang]["sections"][0]["blocks"]
                    for documents in (unasked, self.documents["cookies"])
                )
                self.assertEqual(len(said), len(asked) + 1)

    def test_german_imprint_names_section_5_ddg(self):
        headings = [s["heading"] for s in self.documents["imprint"]["de"]["sections"]]
        self.assertIn("Angaben gemäß § 5 DDG", headings)

    def test_unchecked_wording_renders_the_draft_line(self):
        markup = _page(self.documents["privacy"]["en"])
        self.assertIn("Draft, not yet checked by a lawyer.", markup)
        self.assertIn('<html lang="en">', markup)

    def test_page_escapes_declared_values(self):
        document = copy.deepcopy(self.documents["licences"]["de"])
        document["sections"][0]["blocks"].append(
            {"kind": "p", "text": "<script>x</script>"}
        )
        markup = _page(document)
        self.assertNotIn("<script>x</script>", markup)
        self.assertIn(html.escape("<script>x</script>"), markup)

    def test_site_section_is_addressable_by_its_domain(self):
        markup = _page(self.documents["privacy"]["de"])
        self.assertIn('id="git.example.org"', markup)
        self.assertIn(
            '<div id="infinito-consent-settings"></div>',
            _page(self.documents["cookies"]["de"]),
        )

    def test_every_address_of_a_site_leads_to_its_one_section(self):
        chat = {"server": "chat.example.org", "client": "client.example.org"}
        domains = {**DOMAINS, "web-app-chat": chat}
        page = _documents(domains, popup=True)["privacy"]["en"]
        parts = _page(page).split("<section ")
        found = [
            {domain for domain in chat.values() if f'id="{domain}"' in part}
            for part in parts
        ]
        self.assertEqual([hit for hit in found if hit], [set(chat.values())])


if __name__ == "__main__":
    unittest.main()
