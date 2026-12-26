from __future__ import annotations

from typing import Any

from utils.legal.native import NO_ROUTE, entry_links, route_of
from utils.legal.vocabulary import LEGAL_ROLE, consent_categories

STORAGE_FIELDS = ("name", "kind", "category")


def _storage(facts: dict[str, Any], application_id: str) -> list[dict[str, Any]]:
    roles = facts["roles"]
    sources = [application_id, *facts["shared"].get(application_id, [])]
    if LEGAL_ROLE in roles and LEGAL_ROLE not in sources:
        sources.append(LEGAL_ROLE)
    return [
        {**{field: entry[field] for field in STORAGE_FIELDS}, "role": role}
        for role in sources
        for entry in roles[role]["storage"]
    ]


def spec_facts(
    facts: dict[str, Any],
    application_id: str,
    legal: dict[str, Any],
    vocabulary: dict[str, Any],
) -> dict[str, Any]:
    """
    Args:
        facts: the mapping ``utils.legal.facts.collect`` returns for the host.
        application_id: the role whose Playwright run checks its site.
        legal: the page addresses, ``service_provider.legal``.
        vocabulary: the mapping ``utils.legal.vocabulary.load_vocabulary`` returns.

    Returns:
        What the legal checks of the role's Playwright run compare against:
        ``route``, ``selector``, ``paths`` and ``page`` of its native entry,
        ``entries`` (``{topic, url}`` of the generated pages it must lead to),
        ``storage`` (``{name, kind, category, role}`` declared by the role, by
        every shared service it uses and by the legal role) and ``consent``
        (the sorted categories that need consent). A role without a
        declaration on the host yields route ``none`` and no storage.
    """
    consent = sorted(consent_categories(vocabulary))
    declaration = facts["roles"].get(application_id)
    if declaration is None:
        return {
            "route": NO_ROUTE,
            "selector": "",
            "paths": {},
            "page": "",
            "entries": [],
            "storage": [],
            "consent": consent,
        }
    native = declaration.get("native_entry") or {}
    return {
        "route": route_of(declaration),
        "selector": native.get("selector", ""),
        "paths": dict(native.get("paths") or {}),
        "page": native.get("page", ""),
        "entries": entry_links(legal, facts["sites"].get(application_id, "")),
        "storage": _storage(facts, application_id),
        "consent": consent,
    }
