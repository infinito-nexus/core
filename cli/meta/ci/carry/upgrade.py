"""Inventory overrides of the upgrade pass of a migration row.

The CI stack is thrown away after the row, so every backup an upgrade asks
the operator to confirm is confirmed here; the guards themselves stay intact
for every other deploy.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from plugins.filter.merge.with_defaults import merge_with_defaults
from utils.roles.entity.name import entity_name

POSTGRES = "svc-db-postgres"


def upgrade_applications() -> dict[str, Any]:
    """Returns:
    the ``applications`` overrides that confirm the backup of every upgrade
    guard pass 2 of a migration row runs into.
    """
    return {
        POSTGRES: {
            "services": {entity_name(POSTGRES): {"upgrade": {"backup_confirmed": True}}}
        }
    }


def with_upgrade(payload: dict[str, Any]) -> dict[str, Any]:
    """Args:
        payload: an inventory ``--vars`` object.

    Returns:
        *payload* with :func:`upgrade_applications` merged into its
        ``applications``.
    """
    return {
        **payload,
        "applications": merge_with_defaults(
            payload.get("applications") or {}, upgrade_applications()
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m cli.meta.ci.carry.upgrade",
        description="Print an inventory --vars JSON object with the overrides "
        "of a migration row's upgrade pass merged in.",
    )
    parser.add_argument("vars", help="the --vars JSON object to extend")
    args = parser.parse_args(argv)
    try:
        payload = json.loads(args.vars)
    except json.JSONDecodeError as exc:
        parser.error(f"vars must be valid JSON: {exc}")
    if not isinstance(payload, dict):
        parser.error("vars must be a JSON object")
    print(json.dumps(with_upgrade(payload), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
