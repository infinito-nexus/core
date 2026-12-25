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


def _documents():
    instance = copy.deepcopy(INSTANCE)
    instance["legal"]["statements"]["accessibility"] = "We aim for WCAG 2.1 AA."
    facts = collect(applications(), ["web-app-gitea", "web-app-chat"], DOMAINS)
    models = build_pages(
        facts, instance, STATISTICS, load_vocabulary(PROJECT_ROOT)["eea"]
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
        cls.documents = _documents()

    def test_every_block_a_page_uses_exists_in_the_catalog(self):
        self.assertEqual(
            list(self.documents),
            ["imprint", "privacy", "cookies", "ai", "licences", "accessibility"],
        )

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


if __name__ == "__main__":
    unittest.main()
