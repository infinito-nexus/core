from __future__ import annotations

import unittest
from html.parser import HTMLParser

from tests.utils.nginx_access import render
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TEMPLATE = "roles/sys-svc-webserver-core/templates/access_refused.html.j2"
SOURCE = load_yaml_any(
    str(PROJECT_ROOT / "roles/sys-svc-webserver-core/files/access_refused_i18n.yml")
)
GERMAN = {
    "title": "Zugriff verweigert",
    "text": "Diese Adresse ist fuer diesen Teil des Dienstes nicht zugelassen.",
    "hint": "Verbinden Sie sich aus einem vertrauten Netz und versuchen Sie es erneut.",
    "dir": "ltr",
}


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.lang = ""
        self.links: list[str] = []
        self.text: list[str] = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "html":
            self.lang = values.get("lang", "")
        for name in ("href", "action", "src"):
            if values.get(name):
                self.links.append(values[name])

    def handle_data(self, data):
        if data.strip():
            self.text.append(data.strip())


def page(code: str, texts: dict[str, str]) -> _Page:
    parsed = _Page()
    parsed.feed(
        render(
            TEMPLATE,
            lambda *_args, **_kwargs: None,
            access_refused_entry={"key": code, "value": texts},
        )
    )
    return parsed


class TestAccessRefusedPage(unittest.TestCase):
    def test_the_refusal_page_has_no_access_request_link(self) -> None:
        for code, texts in (("en", {**SOURCE, "dir": "ltr"}), ("de", GERMAN)):
            with self.subTest(code=code):
                parsed = page(code, texts)
                self.assertEqual(parsed.lang, code)
                self.assertEqual(parsed.links, [])
                self.assertIn(texts["title"], parsed.text)
                self.assertIn(texts["text"], parsed.text)

    def test_the_page_speaks_the_language_of_its_catalogue_entry(self) -> None:
        self.assertNotIn(SOURCE["title"], page("de", GERMAN).text)


if __name__ == "__main__":
    unittest.main()
