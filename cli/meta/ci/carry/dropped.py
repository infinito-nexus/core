"""Applications a migration row's baseline deployed and its upgrade pass leaves out."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from cli.meta.ci.carry.__main__ import ROLES_DIR, inventories_of
from utils.cache.applications import get_application_defaults
from utils.inventory.groups import inventory_groups
from utils.roles.entity.name import entity_name

if TYPE_CHECKING:
    from collections.abc import Iterable

DEVICES = "devices.yml"


def applications_of(base: Path, known: Iterable[str]) -> set[str]:
    """Args:
        base: the inventory directory the deploy was handed.
        known: application ids the tree under test knows.

    Returns:
        the *known* applications any round inventory of *base* deploys.
    """
    groups: set[str] = set()
    for tree in inventories_of(base):
        devices = tree / DEVICES
        if devices.is_file():
            groups |= inventory_groups(str(devices))
    return groups & set(known)


def dropped(baseline: Iterable[str], deployed: Iterable[str]) -> list[str]:
    """Args:
        baseline: applications the baseline deployed.
        deployed: applications the upgrade pass deploys.

    Returns:
        the *baseline* applications left out of *deployed*, without those whose
        entity a deployed application took over, since they share its data.
    """
    kept = {entity_name(app) for app in deployed}
    return sorted(app for app in baseline if entity_name(app) not in kept)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m cli.meta.ci.carry.dropped",
        description="Print the applications an inventory and its rounds deploy; "
        "with --baseline only those of the baseline they no longer deploy.",
    )
    parser.add_argument("inventory", type=Path)
    parser.add_argument(
        "--baseline", help="space-separated applications the baseline deployed"
    )
    args = parser.parse_args(argv)
    found = applications_of(
        args.inventory, get_application_defaults(roles_dir=ROLES_DIR)
    )
    if not found:
        parser.error(f"{args.inventory} and its rounds deploy no known application")
    if args.baseline is None:
        print(" ".join(sorted(found)))
    else:
        print(" ".join(dropped(args.baseline.split(), found)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
