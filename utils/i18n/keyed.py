"""Catalogues keyed by name, as browser code reads them, built from core's or a role's catalogs."""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

from utils.i18n.catalog import catalog_path, read_catalog, translations
from utils.i18n.languages import (
    SOURCE_LANGUAGE,
    catalog_languages,
    domain_languages,
    load_languages,
)

if TYPE_CHECKING:
    from collections.abc import Callable


@cache
def _parsed_translations(
    path: str, mtime_ns: int, size: int
) -> dict[tuple[str | None, str], str]:
    """
    Args:
        path: ``.po`` file to parse.
        mtime_ns: its modification time, part of the cache key only.
        size: its size in bytes, part of the cache key only.

    Returns:
        The file's usable translations; callers MUST NOT mutate the result.
    """
    return translations(read_catalog(Path(path)))


def _file_translations(path: Path) -> dict[tuple[str | None, str], str]:
    stat = path.stat()
    return _parsed_translations(str(path), stat.st_mtime_ns, stat.st_size)


def keyed_catalogue(
    root: Path,
    context: Callable[[str], str],
    source: dict[str, str],
    catalogs: Path,
    domain: str,
) -> dict[str, dict[str, str]]:
    """Return ``source`` in English and every language that translates any of it.

    Args:
        root: repository root, whose ``meta/languages.yml`` names the languages.
        context: maps a key to the ``msgctxt`` of its message.
        source: key mapped to its English text.
        catalogs: directory holding the ``locale/`` to read, ``root`` for core.
        domain: gettext domain of those catalogs.

    Returns:
        ISO 639-1 code mapped to ``{key: text, "dir": direction}``; a key a
        language leaves untranslated keeps its English text.
    """
    languages = load_languages(root)
    catalogue = {
        SOURCE_LANGUAGE: {**source, "dir": languages[SOURCE_LANGUAGE]["direction"]}
    }
    for code in catalog_languages(languages):
        path = catalog_path(catalogs, code, domain)
        if not path.is_file():
            continue
        found = _file_translations(path)
        texts = {key: found.get((context(key), text)) for key, text in source.items()}
        if any(texts.values()):
            catalogue[code] = {
                **{key: texts[key] or source[key] for key in source},
                "dir": languages[code]["direction"],
            }
    return catalogue


def source_keyed_catalogues(
    root: Path, prefixes: tuple[str, ...]
) -> dict[str, dict[str, str]]:
    """Return catalogues keyed by the English source text, as port-ui reads them.

    Args:
        root: repository root.
        prefixes: ``msgctxt`` prefixes of the messages to include, e.g. ``role:``.

    Returns:
        ISO 639-1 code mapped to ``{english: translation}`` for every language
        that translates at least one included message.
    """
    catalogues = {}
    for code in domain_languages(load_languages(root), "core"):
        path = catalog_path(root, code, "core")
        if not path.is_file():
            continue
        entries: dict[str, str] = {}
        for (context, msgid), msgstr in sorted(_file_translations(path).items()):
            if context and context.startswith(prefixes):
                entries.setdefault(msgid, msgstr)
        if entries:
            catalogues[code] = entries
    return catalogues
