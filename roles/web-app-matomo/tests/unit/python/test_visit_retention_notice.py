# covers: roles/web-svc-legal/locale/** tests/unit/python/utils/legal/_fixtures.py utils/legal/**
from __future__ import annotations

import copy
import unittest

from tests.unit.python.utils.legal._fixtures import INSTANCE
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.legal.facts import collect
from utils.legal.pages.build import build_pages
from utils.legal.pages.render import render_all
from utils.legal.pages.sources import texts
from utils.legal.vocabulary import load_vocabulary
from utils.roles.mapping import ROLE_FILE_META_LEGAL, ROLE_FILE_META_SERVICES

APP = "web-app-matomo"
ROLE = PROJECT_ROOT / "roles" / APP
DOMAIN = "matomo.example.org"
VOCABULARY = load_vocabulary(PROJECT_ROOT)
KEPT = {"en": "{} days", "de": "{} Tage"}


def _statistics_rows(services: dict) -> dict[str, list[list]]:
    legal = load_yaml_any(str(ROLE / ROLE_FILE_META_LEGAL))
    facts = collect(
        {APP: {"legal": legal, "services": services}}, [APP], {APP: DOMAIN}, []
    )
    pages = build_pages(
        facts, copy.deepcopy(INSTANCE), None, VOCABULARY["eea"], popup=True
    )
    rendered = render_all(pages, texts(PROJECT_ROOT), {})["privacy"]
    found = {}
    for language, page in rendered.items():
        purpose = texts(PROJECT_ROOT)[language]["purpose_statistics"]
        found[language] = [
            row
            for section in page["sections"]
            for block in section["blocks"]
            if block["kind"] == "table"
            for row in block["rows"]
            if purpose in row
        ]
    return found


class TestNoticeNamesTheNumberInForce(unittest.TestCase):
    def setUp(self) -> None:
        self.services = copy.deepcopy(
            load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
        )
        self.tracking = self.services["matomo"]["tracking"]

    def _assert_named(self, days: int) -> None:
        rows = _statistics_rows(self.services)
        for language, wording in KEPT.items():
            with self.subTest(language=language, days=days):
                self.assertEqual(len(rows[language]), 1)
                self.assertIn(wording.format(days), rows[language][0])

    def test_the_number_of_the_role(self) -> None:
        self._assert_named(self.tracking["retention_days"])

    def test_the_number_of_an_inventory(self) -> None:
        other = self.tracking["retention_days"] + 17
        self.tracking["retention_days"] = other
        self._assert_named(other)


if __name__ == "__main__":
    unittest.main()
