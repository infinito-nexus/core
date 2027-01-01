from __future__ import annotations

from typing import Any

from utils.legal.pages.blocks import link, para, section, statement, table, term
from utils.legal.pages.instance import text
from utils.legal.pages.notice import imprint, privacy

PAGES = (
    "imprint",
    "privacy",
    "cookies",
    "ai",
    "licences",
    "accessibility",
    "terms",
)
STATEMENT_PAGES = ("accessibility", "terms")
_STORAGE_HEAD = [
    "column_name",
    "column_kind",
    "column_purpose",
    "column_category",
    "column_lifetime",
    "column_party",
    "column_source",
]


def _storage_rows(
    sources: list[str], roles: dict[str, dict[str, Any]]
) -> list[list[Any]]:
    return [
        [
            entry["name"],
            term(f"kind_{entry['kind']}"),
            term(f"purpose_{entry['purpose']}"),
            term(f"category_{entry['category']}"),
            term(f"retention_{entry['lifetime']}"),
            term(f"party_{entry['party']}"),
            source,
        ]
        for source in sources
        for entry in roles[source]["storage"]
    ]


def _cookies_short(statistics: dict[str, str] | None) -> list[dict[str, Any]]:
    unasked = statistics is not None and statistics["before_consent"] != "none"
    return [
        para("cookies_short_consent"),
        *([para("cookies_short_measured")] if unasked else []),
        para("cookies_short_statistics"),
        para("cookies_short_change"),
    ]


def cookies(
    facts: dict[str, Any], statistics: dict[str, str] | None, *, popup: bool
) -> dict[str, Any]:
    """
    Args:
        facts: the mapping ``utils.legal.facts.collect`` returns.
        statistics: the Matomo levels in force, ``None`` without Matomo.
        popup: whether the consent window asks the visitor.

    Returns:
        The cookie list with the consent settings, one table of the whole
        instance and one per site that sets anything.
    """
    roles = facts["roles"]
    intro = [
        para("cookies_intro"),
        para("cookies_preferences"),
        para("cookies_statistics"),
    ]
    if not popup:
        intro.append(para("cookies_unasked"))
    if statistics is not None:
        intro.append(
            para(
                "privacy_statistics_levels",
                before=term(f"level_{statistics['before_consent']}"),
                after=term(f"level_{statistics['after_consent']}"),
            )
        )
    rows = _storage_rows(sorted(roles), roles)
    sections = [
        section("about", "cookies_about", intro),
        section(
            "settings",
            "cookies_settings",
            [para("cookies_settings_text"), {"settings": True}],
        ),
        section(
            "all",
            "cookies_all",
            [table(_STORAGE_HEAD, rows) if rows else para("cookies_none")],
        ),
    ]
    for app, domain in sorted(facts["sites"].items(), key=lambda pair: pair[1]):
        site_rows = _storage_rows([app, *facts["shared"][app]], roles)
        if site_rows:
            sections.append(
                section(
                    domain,
                    "cookies_site",
                    [table(_STORAGE_HEAD, site_rows)],
                    domain=domain,
                )
            )
    return {
        "name": "cookies",
        "title": "cookies_title",
        "short": _cookies_short(statistics),
        "sections": sections,
    }


def _yes_no(value: bool) -> dict[str, str]:
    return term("answer_yes" if value else "answer_no")


def ai(facts: dict[str, Any]) -> dict[str, Any] | None:
    """
    Args:
        facts: the mapping ``utils.legal.facts.collect`` returns.

    Returns:
        The AI notice, ``None`` when no deployed role lets a person talk to an
        AI system or generates synthetic content.
    """
    rows = [
        [
            app,
            facts["sites"].get(app, ""),
            _yes_no(declaration["ai"]["interaction"]),
            _yes_no(declaration["ai"]["synthetic"]),
            term(f"models_{declaration['ai']['models']}"),
        ]
        for app, declaration in sorted(facts["roles"].items())
        if declaration["ai"]["interaction"] or declaration["ai"]["synthetic"]
    ]
    if not rows:
        return None
    head = [
        "column_source",
        "column_site",
        "column_interaction",
        "column_synthetic",
        "column_models",
    ]
    return {
        "name": "ai",
        "title": "ai_title",
        "short": [para("ai_short_where"), para("ai_short_check")],
        "sections": [
            section("systems", "ai_systems", [para("ai_intro"), table(head, rows)])
        ],
    }


def licences(facts: dict[str, Any]) -> dict[str, Any]:
    """
    Args:
        facts: the mapping ``utils.legal.facts.collect`` returns.

    Returns:
        The licence of the upstream of every deployed role, from its
        ``meta/license.yml``.
    """
    rows = [
        [app, link(str(licence["url"]), str(licence["spdx"]))]
        for app, licence in sorted(facts["licences"].items())
    ]
    blocks = [para("licences_intro")]
    blocks.append(
        table(["column_source", "column_licence"], rows)
        if rows
        else para("licences_none")
    )
    return {
        "name": "licences",
        "title": "licences_title",
        "short": [para("licences_short")],
        "sections": [section("roles", "licences_roles", blocks)],
    }


def build_pages(
    facts: dict[str, Any],
    instance: dict[str, Any],
    statistics: dict[str, str] | None,
    eea: frozenset[str],
    *,
    popup: bool,
) -> dict[str, dict[str, Any]]:
    """
    Args:
        facts: the mapping ``utils.legal.facts.collect`` returns.
        instance: the merged ``service_provider`` mapping.
        statistics: ``services.matomo.tracking`` levels, ``None`` without Matomo.
        eea: ISO codes of the EU and EEA states.
        popup: whether the consent window asks the visitor.

    Returns:
        Page name mapped to its language-neutral model, in the order of
        :data:`PAGES`; a page without facts is absent.
    """
    publishes = any(d["publishes_user_content"] for d in facts["roles"].values())
    built: dict[str, dict[str, Any] | None] = {
        "imprint": imprint(instance, publishes),
        "privacy": privacy(instance, facts, statistics, eea),
        "cookies": cookies(facts, statistics, popup=popup),
        "ai": ai(facts),
        "licences": licences(facts),
    }
    for name in STATEMENT_PAGES:
        supplied = text(instance, f"legal.statements.{name}")
        built[name] = (
            {
                "name": name,
                "title": f"{name}_title",
                "short": [],
                "sections": [section(name, f"{name}_title", [statement(supplied)])],
            }
            if supplied
            else None
        )
    return {name: built[name] for name in PAGES if built[name] is not None}
