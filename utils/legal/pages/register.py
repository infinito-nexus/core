from __future__ import annotations

import hashlib
from typing import Any

CHROME = frozenset(
    {
        "draft_notice",
        "nav_label",
        "language_label",
        "contents_label",
        "link_new_tab",
    }
)


def digest(wording: str) -> str:
    """
    Args:
        wording: the text of one block in one language.

    Returns:
        Its SHA-256 hex digest, as the register records it.
    """
    return hashlib.sha256(wording.encode("utf-8")).hexdigest()


def unchecked(
    keys: set[str] | frozenset[str],
    texts: dict[str, dict[str, str]],
    register: dict[str, Any],
) -> frozenset[str]:
    """
    Args:
        keys: text block keys to look at.
        texts: language mapped to ``{key: wording}``.
        register: ``files/register.yml`` of web-svc-legal, key mapped to
            ``{checked: <date>, digests: {<language>: <sha256>}}``.

    Returns:
        The keys whose wording in some language differs from the checked one
        or that the register does not hold.
    """
    found = set()
    for key in keys:
        entry = register.get(key)
        if not isinstance(entry, dict) or not entry.get("checked"):
            found.add(key)
            continue
        recorded = entry.get("digests") or {}
        if any(
            recorded.get(lang) != digest(words[key]) for lang, words in texts.items()
        ):
            found.add(key)
    return frozenset(found)


def released(texts: dict[str, dict[str, str]], register: dict[str, Any]) -> bool:
    """
    Args:
        texts: language mapped to ``{key: wording}`` of the whole legal catalog.
        register: ``files/register.yml`` of web-svc-legal.

    Returns:
        Whether every block outside :data:`CHROME` is checked in every language;
        a superset of the blocks any page renders, so a true value holds for
        every page.
    """
    source = next(iter(texts.values()))
    keys = {key for key in source if key != "dir" and key not in CHROME}
    return not unchecked(keys, texts, register)


def entry(key: str, texts: dict[str, dict[str, str]], date: str) -> dict[str, Any]:
    """
    Args:
        key: the checked text block.
        texts: language mapped to ``{key: wording}``.
        date: ISO date of the check.

    Returns:
        The register entry recording the current wording of ``key`` as checked.
    """
    return {
        "checked": date,
        "digests": {lang: digest(words[key]) for lang, words in sorted(texts.items())},
    }
