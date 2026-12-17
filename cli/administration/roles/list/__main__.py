from __future__ import annotations

import argparse

from cli.administration.roles.marker import custom_entries, placed_roles, provenance
from utils.cache import ROLES_DIR


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Print the custom roles a pull placed under roles/ of this checkout, "
            "one per line with its source and resolved commit."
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
    for role in placed_roles(ROLES_DIR):
        print(f"{role.name}: {provenance(role)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
