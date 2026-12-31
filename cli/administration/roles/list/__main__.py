from __future__ import annotations

import argparse

from cli.administration.roles.marker import (
    custom_entries,
    placed_roles,
    provenance,
    replaced_pin,
)
from utils.cache import ROLES_DIR

COLUMNS: tuple[str, ...] = ("ROLE", "SOURCE", "FORK OF")
NO_FORK: str = "-"


def table(rows: list[tuple[str, ...]]) -> list[str]:
    """
    Args:
        rows: the lines of the table, the header first, all of one length.

    Returns:
        One line per row, every column but the last padded to its widest cell.
    """
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    return [
        "  ".join(
            cell.ljust(width) for cell, width in zip(row, widths, strict=True)
        ).rstrip()
        for row in rows
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Print the custom roles a pull placed under roles/ of this checkout, "
            "one per line with its source and resolved commit and, for the fork "
            f"of an official role, the registry pin it stands in for ({NO_FORK} "
            "for every other role)."
        )
    )
    parser.add_argument(
        "--paths",
        action="store_true",
        help=(
            "print instead every external role directory, placed or not, as "
            "roles/<name> relative to the checkout: each web-app-cst-* one and "
            "each one carrying a pull marker, which Git does not list"
        ),
    )
    args = parser.parse_args(argv)
    if args.paths:
        for entry in custom_entries(ROLES_DIR):
            if entry.is_dir() and not entry.is_symlink():
                print(entry.relative_to(ROLES_DIR.parent).as_posix())
        return 0
    rows = [
        (role.name, provenance(role), replaced_pin(role) or NO_FORK)
        for role in placed_roles(ROLES_DIR)
    ]
    if rows:
        print("\n".join(table([COLUMNS, *rows])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
