from __future__ import annotations

from typing import Any

from babel import Locale

from utils.legal.pages.register import CHROME, unchecked

LANGUAGES = ("en", "de")
ENDONYMS = {"en": "English", "de": "Deutsch"}
CHROME_LABELS = sorted(CHROME - {"draft_notice"})


def wordings(catalogue: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """
    Args:
        catalogue: ``lookup('i18n_catalogue', 'legal', ...)``, language mapped
            to ``{key: text, "dir": direction}``.

    Returns:
        ``{language: {key: text}}`` for every language of :data:`LANGUAGES`.

    Raises:
        KeyError: a language of :data:`LANGUAGES` has no catalog, naming it.
    """
    missing = [lang for lang in LANGUAGES if lang not in catalogue]
    if missing:
        raise KeyError(f"the legal catalog lacks the language(s) {missing}")
    return {
        lang: {key: text for key, text in catalogue[lang].items() if key != "dir"}
        for lang in LANGUAGES
    }


def _country(code: str, lang: str) -> str:
    names = Locale.parse(lang).territories
    if code not in names:
        raise ValueError(f"`{code}` is the ISO 3166-1 alpha-2 code of no country")
    return names[code]


def _lines(block: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "lines", "lines": block["lines"]}


def _link(block: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "link", "href": block["link"], "label": block["label"]}


def _text(block: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "text", "paragraphs": block["text"]}


class _Page:
    def __init__(self, words: dict[str, str], lang: str) -> None:
        self.words = words
        self.lang = lang
        self.used: set[str] = set()

    def word(self, key: str) -> str:
        if key not in self.words:
            raise KeyError(f"text block `{key}` is missing in the legal catalog")
        self.used.add(key)
        return self.words[key]

    def cell(self, value: Any) -> str:
        if isinstance(value, dict) and "term" in value:
            return self.word(value["term"])
        if isinstance(value, dict) and "terms" in value:
            return ", ".join(self.word(key) for key in value["terms"])
        if isinstance(value, dict) and "country" in value:
            return _country(value["country"], self.lang)
        return str(value)

    def say(self, key: str, args: dict[str, Any]) -> str:
        return self.word(key).format_map(
            {name: self.cell(v) for name, v in args.items()}
        )

    def _para(self, block: dict[str, Any]) -> dict[str, Any]:
        return {"kind": "p", "text": self.say(block["p"], block["args"])}

    def _list(self, block: dict[str, Any]) -> dict[str, Any]:
        return {
            "kind": "list",
            "entries": [self.say(item["p"], item["args"]) for item in block["list"]],
        }

    def _cell(self, value: Any) -> str | dict[str, Any]:
        if isinstance(value, dict) and "link" in value:
            return _link(value)
        return self.cell(value)

    def _table(self, block: dict[str, Any]) -> dict[str, Any]:
        spec = block["table"]
        return {
            "kind": "table",
            "head": [self.word(key) for key in spec["head"]],
            "rows": [[self._cell(cell) for cell in row] for row in spec["rows"]],
        }

    def short(self, paragraphs: list[dict[str, Any]]) -> dict[str, Any] | None:
        if not paragraphs:
            return None
        return {
            "heading": self.word("short_heading"),
            "entries": [self.say(item["p"], item["args"]) for item in paragraphs],
            "note": self.word("short_note"),
        }

    def block(self, block: dict[str, Any]) -> dict[str, Any]:
        builders = (
            ("p", self._para),
            ("lines", _lines),
            ("link", _link),
            ("list", self._list),
            ("table", self._table),
            ("text", _text),
        )
        for key, build in builders:
            if key in block:
                return build(block)
        if block.get("settings"):
            return {"kind": "settings"}
        raise ValueError(f"unknown block {sorted(block)}")


def render_page(
    page: dict[str, Any],
    pages: list[str],
    lang: str,
    texts: dict[str, dict[str, str]],
    register: dict[str, Any],
) -> dict[str, Any]:
    """
    Args:
        page: one model of ``utils.legal.pages.build.build_pages``.
        pages: names of every rendered page, for the navigation.
        lang: language of this document.
        texts: the mapping :func:`wordings` returns.
        register: ``files/register.yml`` of web-svc-legal.

    Returns:
        The document the page template renders: every text resolved,
        ``draft`` holding the draft line while a block of the page is
        unchecked, and ``blocks`` naming the text blocks the page shows.
    """
    state = _Page(texts[lang], lang)
    title = state.word(page["title"])
    short = state.short(page["short"])
    sections = [
        {
            "id": spec["id"],
            "further": spec["further"],
            "heading": state.say(spec["heading"], spec["args"]),
            "blocks": [state.block(block) for block in spec["blocks"]],
        }
        for spec in page["sections"]
    ]
    draft = bool(unchecked(state.used, texts, register))
    chrome = _Page(texts[lang], lang)
    return {
        "lang": lang,
        "name": page["name"],
        "title": title,
        "draft": chrome.word("draft_notice") if draft else "",
        **{key: chrome.word(key) for key in CHROME_LABELS},
        "short": short,
        "nav": [
            {
                "href": f"{name}.html",
                "label": chrome.word(f"{name}_title"),
                "current": name == page["name"],
            }
            for name in pages
        ],
        "languages": [
            {
                "href": f"?lang={code}",
                "label": ENDONYMS[code],
                "code": code,
                "current": code == lang,
            }
            for code in LANGUAGES
        ],
        "sections": sections,
        "blocks": sorted(state.used),
    }


def render_all(
    models: dict[str, dict[str, Any]],
    texts: dict[str, dict[str, str]],
    register: dict[str, Any],
) -> dict[str, dict[str, dict[str, Any]]]:
    """
    Args:
        models: the mapping ``utils.legal.pages.build.build_pages`` returns.
        texts: the mapping :func:`wordings` returns.
        register: ``files/register.yml`` of web-svc-legal.

    Returns:
        Page name mapped to language mapped to its document.
    """
    names = list(models)
    return {
        name: {
            lang: render_page(model, names, lang, texts, register) for lang in LANGUAGES
        }
        for name, model in models.items()
    }
