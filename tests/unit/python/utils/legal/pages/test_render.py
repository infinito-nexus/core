# covers: roles/**
from __future__ import annotations

import copy
import unittest

from tests.unit.python.utils.legal._fixtures import (
    DOMAINS,
    INSTANCE,
    VOCABULARY,
    applications,
)
from utils.legal.facts import collect
from utils.legal.pages.blocks import country, para, section
from utils.legal.pages.build import build_pages
from utils.legal.pages.register import entry
from utils.legal.pages.render import render_all, wordings


class _Words(dict):
    def __init__(self, lang):
        super().__init__()
        self.lang = lang

    def __eq__(self, other):
        return (
            isinstance(other, _Words)
            and other.lang == self.lang
            and super().__eq__(other)
        )

    def __contains__(self, key):
        return True

    def __missing__(self, key):
        return f"{self.lang}:{key}"


def _texts():
    return {"en": _Words("en"), "de": _Words("de")}


def _models():
    facts = collect(applications(), ["web-app-gitea", "web-app-chat"], DOMAINS, [])
    return build_pages(
        facts, copy.deepcopy(INSTANCE), None, VOCABULARY["eea"], popup=True
    )


def _texts_of(section):
    return [block["text"] for block in section["blocks"] if block["kind"] == "p"]


class TestRender(unittest.TestCase):
    def test_every_page_renders_in_english_and_german(self):
        documents = render_all(_models(), _texts(), {})
        self.assertEqual(sorted(documents["imprint"]), ["de", "en"])
        self.assertEqual(documents["imprint"]["de"]["title"], "de:imprint_title")

    def test_terms_and_placeholders_resolve_in_the_page_language(self):
        words = {
            "en": _Merged("en", {"privacy_site": "Site {domain}"}),
            "de": _Merged("de", {"privacy_site": "Website {domain}"}),
        }
        document = render_all(_models(), words, {})["privacy"]["de"]
        headings = [part["heading"] for part in document["sections"]]
        self.assertIn("Website git.example.org", headings)

    def test_unchecked_block_marks_the_page_as_draft(self):
        document = render_all(_models(), _texts(), {})["cookies"]["en"]
        self.assertEqual(document["draft"], "en:draft_notice")

    def test_checked_page_drops_the_draft_line_and_a_change_brings_it_back(self):
        texts = _texts()
        first = render_all(_models(), texts, {})["licences"]["en"]
        register = {key: entry(key, texts, "2026-12-20") for key in first["blocks"]}
        self.assertEqual(
            render_all(_models(), texts, register)["licences"]["en"]["draft"], ""
        )
        changed = {lang: _Merged(lang, {"licences_intro": "changed"}) for lang in texts}
        self.assertEqual(
            render_all(_models(), changed, register)["licences"]["en"]["draft"],
            "en:draft_notice",
        )

    def test_navigation_lists_every_rendered_page(self):
        document = render_all(_models(), _texts(), {})["imprint"]["en"]
        self.assertEqual(
            [entry["href"] for entry in document["nav"]],
            [
                "imprint.html",
                "privacy.html",
                "cookies.html",
                "ai.html",
                "licences.html",
            ],
        )

    def test_table_cells_join_translated_terms(self):
        document = render_all(_models(), _texts(), {})["privacy"]["en"]
        site = next(
            part for part in document["sections"] if part["id"] == "git.example.org"
        )
        table = next(block for block in site["blocks"] if block["kind"] == "table")
        self.assertEqual(table["rows"][0][1], "en:data_identity, en:data_contact")
        self.assertEqual(_texts_of(site), ["en:privacy_site_intro"])


class TestCountry(unittest.TestCase):
    def _said(self, code):
        text = {"note": "-> {country}"}
        words = {lang: _Merged(lang, text) for lang in ("en", "de")}
        blocks = [para("note", country=country(code))]
        page = {
            "name": "privacy",
            "title": "privacy_title",
            "short": [],
            "sections": [section("site", "privacy_site", blocks)],
        }
        documents = render_all({"privacy": page}, words, {})["privacy"]
        return [_texts_of(documents[lang]["sections"][0]) for lang in ("en", "de")]

    def test_a_country_has_its_name_in_the_page_language(self):
        self.assertEqual(
            self._said("US"), [["-> United States"], ["-> Vereinigte Staaten"]]
        )

    def test_a_code_of_no_country_is_refused_with_the_code(self):
        with self.assertRaisesRegex(ValueError, "`QQ`"):
            self._said("QQ")


class _Merged(_Words):
    def __init__(self, lang, fixed):
        super().__init__(lang)
        self.update(fixed)


class TestWordings(unittest.TestCase):
    def test_strips_direction_and_requires_every_language(self):
        catalogue = {"en": {"a": "A", "dir": "ltr"}, "de": {"a": "Ä", "dir": "ltr"}}
        self.assertEqual(wordings(catalogue), {"en": {"a": "A"}, "de": {"a": "Ä"}})
        with self.assertRaisesRegex(KeyError, "de"):
            wordings({"en": {"a": "A"}})


if __name__ == "__main__":
    unittest.main()
