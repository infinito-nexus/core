from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from babel.messages.catalog import Catalog


def incomplete(source: dict[str, str], catalog: Catalog, domain: str) -> list[str]:
    """
    Args:
        source: key mapped to its English text, ``locale/<domain>.yml``.
        catalog: the language's parsed ``.po``.
        domain: gettext domain; a message's context is ``<domain>:<key>``.

    Returns:
        ``<key>: missing``, ``<key>: empty`` or ``<key>: fuzzy`` for every key
        the catalog does not translate usably, in source order.
    """
    problems = []
    for key, text in source.items():
        message = catalog.get(text, context=f"{domain}:{key}")
        if message is None:
            problems.append(f"{key}: missing")
        elif message.fuzzy:
            problems.append(f"{key}: fuzzy")
        elif not message.string:
            problems.append(f"{key}: empty")
    return problems
