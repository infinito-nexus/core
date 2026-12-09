from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.security.pipeline import pipeline

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from cli.contributing.security.issues.tracker import Tracker

COLUMNS = (
    "id",
    "severity",
    "engine",
    "role",
    "service",
    "package",
    "installed",
    "fixed",
    "suppressed_until",
)
BODY_LIMIT = 60000


def severity_counts(rows: Iterable[Mapping[str, Any]]) -> str:
    """Return the distinct CVE count per severity, e.g. ``CRITICAL 7, HIGH 42``."""
    cves: dict[str, set[str]] = {}
    for row in rows:
        cves.setdefault(row["severity"], set()).add(row["id"])
    order = pipeline().SEVERITIES
    ranked = sorted(
        cves,
        key=lambda s: (order.index(s) if s in order else len(order), s),
    )
    return ", ".join(f"{severity} {len(cves[severity])}" for severity in ranked)


def body(rows: Sequence[Mapping[str, Any]], tracker: Tracker) -> str:
    """Render the issue body of one image, unsuppressed and CRITICAL rows first.

    A suppressed CVE stays listed with its ``suppressed_until`` day, so the
    issue remains open while the suppression runs. The head line ends in
    :func:`severity_counts`. The table stops before the body would exceed
    ``BODY_LIMIT`` and names how many rows it left out.
    """
    first = rows[0]
    cves = {row["id"] for row in rows}
    suppressed = {row["id"] for row in rows if row["suppressed_until"]}
    head = [
        (
            f"`{first['image']}` carries {len(cves)} CVE(s) at the scan threshold, "
            f"{len(suppressed)} of them suppressed: {severity_counts(rows)}."
        ),
        "",
        tracker.source(first),
        "",
        "| " + " | ".join(COLUMNS) + " |",
        "|" + "---|" * len(COLUMNS),
    ]
    tail = [
        "",
        (
            "Suppress a CVE in the owning role's `meta/services.yml` under "
            "`<service>.security.suppressions`, see "
            "`docs/contributing/actions/testing/suppression.md`."
        ),
    ]
    table = [
        "| " + " | ".join(str(row[column] or "-") for column in COLUMNS) + " |"
        for row in sorted(
            rows,
            key=lambda r: (
                r["suppressed_until"] is not None,
                r["severity"] != "CRITICAL",
                *(str(r[c]) for c in COLUMNS),
            ),
        )
    ]
    budget = BODY_LIMIT - len("\n".join(head + tail)) - 200
    shown = []
    for line in table:
        budget -= len(line) + 1
        if budget < 0:
            break
        shown.append(line)
    hidden = len(table) - len(shown)
    if hidden:
        shown += [
            "",
            f"{hidden} more row(s) are in {tracker.artifact}.",
        ]
    return "\n".join(head + shown + tail)
