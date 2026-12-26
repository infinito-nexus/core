from __future__ import annotations

from typing import Any

from utils.legal.pages.build import PAGES, STATEMENT_PAGES
from utils.legal.vocabulary import LEGAL_ROLE

PAGE_DIR = "legal"
TOPICS = (*PAGES, "report")


def _has_facts(
    topic: str, roles: dict[str, dict[str, Any]], statements: dict[str, str]
) -> bool:
    if topic == "ai":
        return any(
            d["ai"]["interaction"] or d["ai"]["synthetic"] for d in roles.values()
        )
    if topic in STATEMENT_PAGES:
        return bool(str(statements.get(topic) or "").strip())
    if topic == "report":
        return any(d["publishes_user_content"] for d in roles.values())
    return True


def address(
    topic: str,
    base: str,
    deployed: list[str],
    roles: dict[str, dict[str, Any]],
    statements: dict[str, str],
) -> str:
    """
    Args:
        topic: a page of ``utils.legal.pages.build.PAGES`` or ``report``, the
            DSA reporting way on the imprint.
        base: base URL of web-svc-html, ending in ``/``.
        deployed: the roles of the host, ``group_names``.
        roles: deployed role mapped to its declaration,
            ``utils.legal.facts.declarations``.
        statements: ``service_provider.legal.statements`` of the inventory.

    Returns:
        The page's address, or the empty string while the legal role is not
        deployed or the page has no facts to show.

    Raises:
        ValueError: ``topic`` names no page.
    """
    if topic not in TOPICS:
        raise ValueError(f"legal page `{topic}` is none of {list(TOPICS)}")
    if LEGAL_ROLE not in deployed or not _has_facts(topic, roles, statements):
        return ""
    if topic == "report":
        return f"{base}{PAGE_DIR}/imprint.html#dsa"
    return f"{base}{PAGE_DIR}/{topic}.html"
