from __future__ import annotations

from typing import Any

from utils.legal.pages.blocks import (
    country,
    items,
    lines,
    link,
    para,
    section,
    table,
    term,
    terms,
)
from utils.legal.pages.instance import address_lines, need, text

DISPUTE_MODES = ("", "unwilling", "willing")
RIGHTS = (
    "privacy_right_access",
    "privacy_right_rectification",
    "privacy_right_erasure",
    "privacy_right_restriction",
    "privacy_right_portability",
    "privacy_right_objection",
    "privacy_right_withdraw",
    "privacy_right_complaint",
)
_OPTIONAL_IMPRINT = (
    ("register", "imprint_register", None),
    ("vat_id", "imprint_vat", "vat_id"),
    ("supervisory_authority", "imprint_supervisory", None),
    ("professional_rules", "imprint_rules", None),
    ("editorial_responsible", "imprint_editorial", "name"),
)


def _mail(address: str) -> dict[str, str]:
    return link(f"mailto:{address}", address)


def _provider(instance: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        lines(
            [
                text(instance, "company.titel"),
                *address_lines(need(instance, "company.address")),
            ]
        )
    ]


def _contact(instance: dict[str, Any]) -> list[dict[str, Any]]:
    blocks = [para("contact_email"), _mail(text(instance, "contact.email"))]
    phone = text(instance, "contact.phone")
    if phone:
        blocks.append(para("contact_phone", phone=phone))
    return blocks


def _dispute(instance: dict[str, Any]) -> list[dict[str, Any]]:
    mode = text(instance, "legal.dispute_resolution")
    if mode not in DISPUTE_MODES:
        raise ValueError(
            "service_provider.legal.dispute_resolution must be one of "
            f"{list(DISPUTE_MODES)}, got {mode!r}"
        )
    if mode == "unwilling":
        return [para("imprint_dispute_unwilling")]
    if mode == "willing":
        board = text(instance, "legal.dispute_board")
        if not board:
            raise ValueError(
                "service_provider.legal.dispute_board is required when "
                "dispute_resolution is 'willing'"
            )
        return [para("imprint_dispute_willing"), lines(board.splitlines())]
    return []


def _optional_parts(instance: dict[str, Any]) -> list[dict[str, Any]]:
    parts = []
    for key, block, arg in _OPTIONAL_IMPRINT:
        value = text(instance, f"legal.{key}")
        if value:
            body = (
                lines(value.splitlines())
                if arg is None
                else para(block, **{arg: value})
            )
            parts.append(section(key, f"{block}_heading", [body]))
    return parts


def _reporting(instance: dict[str, Any]) -> dict[str, Any]:
    contact = text(instance, "legal.dsa_contact") or text(instance, "contact.email")
    if not contact:
        raise ValueError(
            "service_provider.legal.dsa_contact or service_provider.contact.email "
            "is required while a deployed role publishes content of its users"
        )
    return section(
        "dsa",
        "dsa_heading",
        [para("dsa_contact_point"), _mail(contact), para("dsa_report")],
    )


def imprint(instance: dict[str, Any], publishes: bool) -> dict[str, Any]:
    """
    Args:
        instance: the merged ``service_provider`` mapping.
        publishes: whether a deployed role publishes content of its users,
            which adds the contact points of Articles 11, 12 and 16 DSA.

    Returns:
        The imprint page under § 5 DDG; every part the inventory leaves
        empty is left out.
    """
    provider = _provider(instance)
    representative = text(instance, "legal.representative")
    if representative:
        provider.append(para("imprint_representative", name=representative))
    sections = [
        section("provider", "imprint_provider", provider),
        section("contact", "contact", _contact(instance)),
        *_optional_parts(instance),
    ]
    dispute = _dispute(instance)
    if dispute:
        sections.append(section("dispute", "imprint_dispute_heading", dispute))
    source = text(instance, "legal.source_code")
    if source:
        sections.append(
            section(
                "source",
                "imprint_source",
                [para("imprint_source_text"), link(source, source)],
            )
        )
    if publishes:
        sections.append(_reporting(instance))
    short = [para("imprint_short_who")]
    if publishes:
        short.append(para("imprint_short_report"))
    return {
        "name": "imprint",
        "title": "imprint_title",
        "short": short,
        "sections": sections,
    }


def _processor_rows(instance: dict[str, Any]) -> list[list[Any]]:
    return [
        [
            str(processor["name"]),
            term(f"purpose_{processor['purpose']}"),
            str(processor["country"]),
            term(f"safeguard_{processor['safeguard']}")
            if processor.get("safeguard")
            else "",
            "service_provider",
        ]
        for processor in need(instance, "legal.processors")
    ]


def _role_rows(app: str, declaration: dict[str, Any]) -> list[list[Any]]:
    rows = [
        [
            recipient["name"],
            term(f"purpose_{entry['purpose']}"),
            recipient["country"],
            term(f"safeguard_{recipient['safeguard']}")
            if "safeguard" in recipient
            else "",
            app,
        ]
        for entry in declaration["processing"]
        for recipient in entry["recipients"]
    ]
    rows += [
        [
            host["host"],
            term(f"purpose_{host['purpose']}"),
            host["country"],
            term(f"safeguard_{host['safeguard']}") if "safeguard" in host else "",
            app,
        ]
        for host in declaration["external_hosts"]
    ]
    return rows


def _recipient_rows(
    instance: dict[str, Any], roles: dict[str, dict[str, Any]]
) -> list[list[Any]]:
    rows = _processor_rows(instance)
    for app, declaration in sorted(roles.items()):
        rows += _role_rows(app, declaration)
    return rows


def _onward_rows(roles: dict[str, dict[str, Any]]) -> list[list[Any]]:
    return [
        [
            recipient["name"],
            term(f"purpose_{entry['purpose']}"),
            recipient["onward"]["country"],
            term(f"safeguard_{recipient['onward']['safeguard']}"),
            app,
        ]
        for app, declaration in sorted(roles.items())
        for entry in declaration["processing"]
        for recipient in entry["recipients"]
        if "onward" in recipient
    ]


def _transfer_rows(
    instance: dict[str, Any], roles: dict[str, dict[str, Any]], eea: frozenset[str]
) -> list[list[Any]]:
    outside = [row for row in _recipient_rows(instance, roles) if row[2] not in eea]
    return outside + _onward_rows(roles)


def _listed(
    head: list[str], rows: list[list[Any]], some: str, none: str
) -> list[dict[str, Any]]:
    return [para(some), table(head, rows)] if rows else [para(none)]


def _summary(
    instance: dict[str, Any],
    roles: dict[str, dict[str, Any]],
    eea: frozenset[str],
) -> list[dict[str, Any]]:
    head = [
        "column_recipient",
        "column_purpose",
        "column_country",
        "column_safeguard",
        "column_source",
    ]
    rows = _recipient_rows(instance, roles)
    transfers = _transfer_rows(instance, roles, eea)
    return [
        *_listed(head, rows, "privacy_recipients", "privacy_no_recipients"),
        *_listed(head, transfers, "privacy_transfers", "privacy_no_transfers"),
    ]


def _recipient_cell(entry: dict[str, Any], models: str) -> Any:
    local = entry.get("models", models) == "instance"
    if entry["purpose"] == "ai" and local and not entry["recipients"]:
        return term("recipient_models_instance")
    return "; ".join(r["name"] for r in entry["recipients"])


def _onward(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    said = [
        para(
            "privacy_site_onward",
            name=recipient["name"],
            country=country(recipient["onward"]["country"]),
            safeguard=term(f"safeguard_{recipient['onward']['safeguard']}"),
        )
        for entry in entries
        for recipient in entry["recipients"]
        if "onward" in recipient
    ]
    return [block for i, block in enumerate(said) if block not in said[:i]]


def _site(
    app: str, providers: list[str], roles: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    entries = [
        (source, entry)
        for source in [app, *providers]
        for entry in roles[source]["processing"]
    ]
    rows = [
        [
            term(f"purpose_{entry['purpose']}"),
            terms([f"data_{item}" for item in entry["data"]]),
            term(f"basis_{entry['basis']}"),
            term(f"retention_{entry['retention']}"),
            _recipient_cell(entry, roles[source]["ai"]["models"]),
            source,
        ]
        for source, entry in entries
    ]
    if not rows:
        return [para("privacy_site_none")]
    head = [
        "column_purpose",
        "column_data",
        "column_basis",
        "column_retention",
        "column_recipient",
        "column_source",
    ]
    onward = _onward([entry for _, entry in entries])
    return [para("privacy_site_intro"), table(head, rows), *onward]


def _officer(instance: dict[str, Any]) -> list[dict[str, Any]]:
    officer = need(instance, "legal.officer")
    if not text(instance, "legal.officer.name"):
        return []
    return [
        section(
            "officer",
            "privacy_officer",
            [
                lines([officer["name"], *str(officer["address"]).splitlines()]),
                _mail(text(instance, "legal.officer.email")),
            ],
        )
    ]


def _statistics(statistics: dict[str, str] | None) -> list[dict[str, Any]]:
    if statistics is None:
        return []
    return [
        section(
            "statistics",
            "privacy_statistics",
            [
                para(
                    "privacy_statistics_levels",
                    before=term(f"level_{statistics['before_consent']}"),
                    after=term(f"level_{statistics['after_consent']}"),
                )
            ],
        )
    ]


def _sites(facts: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        section(
            domain,
            "privacy_site",
            _site(
                app,
                facts["shared"][app],
                {**facts["roles"], **facts["reached"].get(app, {})},
            ),
            further=facts["further"][app],
            domain=", ".join([domain, *facts["further"][app]]),
        )
        for app, domain in sorted(facts["sites"].items(), key=lambda pair: pair[1])
    ]


def _authority(instance: dict[str, Any]) -> list[dict[str, Any]]:
    authority = need(instance, "legal.authority")
    if not text(instance, "legal.authority.name"):
        return []
    blocks = [lines([authority["name"], *str(authority["address"]).splitlines()])]
    url = text(instance, "legal.authority.url")
    if url:
        blocks.append(link(url, url))
    return [section("authority", "privacy_authority", blocks)]


def privacy(
    instance: dict[str, Any],
    facts: dict[str, Any],
    statistics: dict[str, str] | None,
    eea: frozenset[str],
) -> dict[str, Any]:
    """
    Args:
        instance: the merged ``service_provider`` mapping.
        facts: the mapping ``utils.legal.facts.collect`` returns.
        statistics: ``before_consent`` and ``after_consent`` level of
            ``services.matomo.tracking``; ``None`` while Matomo is not deployed.
        eea: ISO codes of the EU and EEA states.

    Returns:
        The privacy notice with every item of Article 13 GDPR, one section
        per site and the summary of the instance.
    """
    controller = [*_provider(instance), *_contact(instance)]
    sections = [
        section("controller", "privacy_controller", controller),
        *_officer(instance),
        *_statistics(statistics),
        *_sites(facts),
        section(
            "instance", "privacy_instance", _summary(instance, facts["roles"], eea)
        ),
        section("rights", "privacy_rights", [items([para(key) for key in RIGHTS])]),
        *_authority(instance),
    ]
    abroad = _transfer_rows(instance, facts["roles"], eea)
    return {
        "name": "privacy",
        "title": "privacy_title",
        "short": [
            para("privacy_short_sites"),
            para("privacy_transfers_some" if abroad else "privacy_no_transfers"),
            para("privacy_short_rights"),
        ],
        "sections": sections,
    }
