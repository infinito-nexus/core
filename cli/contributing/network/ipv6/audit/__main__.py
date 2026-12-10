#!/usr/bin/env python3
"""Print the IPv6 audit report of the role tree.

One line per role: its ``ipv6.state``, ``undeclared`` for a role with a
network surface but no ``meta/networks.yml``, or ``no network surface``,
followed by its schema errors and its open static findings.

Usage:

  cli contributing network ipv6 audit
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter

from utils.networks.audit import ROLES_DIR, RoleAudit, audit_roles


def render(rows: list[RoleAudit]) -> str:
    """The report text.

    Args:
        rows: the audited roles.
    """
    width = max(len(row.role) for row in rows)
    lines: list[str] = []
    for row in rows:
        lines.append(f"{row.role:<{width}}  {row.state}")
        lines.extend(f"    schema: {error}" for error in row.schema)
        lines.extend(f"    finding: {finding}" for finding in row.findings)
    totals = Counter(row.state for row in rows)
    lines.append("")
    lines.append(
        "totals: "
        + ", ".join(f"{state}={count}" for state, count in sorted(totals.items()))
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="cli contributing network ipv6 audit",
        description=(
            "Print every role with its IPv6 audit state, its schema errors "
            "and its open static findings."
        ),
    ).parse_args(argv)
    print(render(audit_roles(ROLES_DIR)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
