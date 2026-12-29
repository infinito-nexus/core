"""Inventory overrides of the upgrade pass of a migration row.

The CI stack is thrown away after the row, so every backup an upgrade asks
the operator to confirm is confirmed here, and every application that runs its
own PostgreSQL moves to the pinned major; the guards themselves stay intact for
every other deploy.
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
    guard pass 2 of a migration row runs into, and that let the own database of
    an application change its major.
    """
    upgrade = {"backup_confirmed": True, "move_major": True}
    return {POSTGRES: {"services": {entity_name(POSTGRES): {"upgrade": upgrade}}}}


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


def json_object(text: str) -> dict[str, Any]:
    """Args:
        text: the ``--vars`` argument as given.

    Returns:
        the parsed JSON object.

    Raises:
        argparse.ArgumentTypeError: *text* is no valid JSON or no object.
    """
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise argparse.ArgumentTypeError(f"vars must be valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise argparse.ArgumentTypeError("vars must be a JSON object")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m cli.meta.ci.carry.upgrade",
        description="Print an inventory --vars JSON object with the overrides "
        "of a migration row's upgrade pass merged in.",
    )
    parser.add_argument(
        "vars", type=json_object, help="the --vars JSON object to extend"
    )
    args = parser.parse_args(argv)
    print(json.dumps(with_upgrade(args.vars), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
