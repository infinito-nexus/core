"""Name the deploys of one night that prove Wazuh sees the applications.

Usage::

    python3 -m utils.tests.wazuh.plan --ledger FILE

Prints ``rows=``, the matrix of the calls of ``call-test-deploy.yml``, and
``planned=``, the applications whose turn it is. ``--ledger`` is what earlier
runs proved and may be missing.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cli.meta.ci.query import discover
from utils.cache.files import read_text
from utils.github.variant import selection
from utils.roles.applications.wazuh.monitoring import WATCHER, read_roles
from utils.tests.wazuh.manager import ROLES_DIR
from utils.tests.wazuh.proof import next_apps

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from datetime import date

    from utils.roles.applications.wazuh.monitoring import RoleMonitoring

APPS_PER_NIGHT = 3
FIXED = (
    {"whitelist": "web-app-pixelfed#0", "modes": "compose", "beside": WATCHER},
    {"whitelist": "web-app-keycloak#0", "modes": "compose", "beside": WATCHER},
    {"whitelist": f"{WATCHER}#0", "modes": "swarm", "beside": ""},
)


def candidates(tokens: Iterable[str]) -> dict[str, str]:
    """
    Args:
        tokens: the ``role#variant`` rows CI can deploy with Docker Compose.

    Returns:
        The first row of each application that no fixed row deploys.
    """
    fixed = {selection.parse(row["whitelist"]).app for row in FIXED}
    found: dict[str, str] = {}
    for token in tokens:
        found.setdefault(selection.parse(token).app, token)
    return {app: token for app, token in found.items() if app not in fixed}


def plan(
    tokens: Iterable[str],
    roles: Iterable[RoleMonitoring],
    ledger: Mapping[str, Any],
    today: date,
) -> tuple[list[dict[str, str]], list[str]]:
    """
    Args:
        tokens: the ``role#variant`` rows CI can deploy with Docker Compose.
        roles: every role with its contract.
        ledger: what earlier runs proved.
        today: the day of the run.

    Returns:
        The rows of this night and the applications whose turn it is.
    """
    rows = candidates(tokens)
    turn = next_apps(rows, roles, ledger, APPS_PER_NIGHT, today)
    return [
        *FIXED,
        *(
            {"whitelist": rows[app], "modes": "compose", "beside": WATCHER}
            for app in turn
        ),
    ], turn


def main(argv: Sequence[str]) -> int:
    """
    Args:
        argv: the arguments.

    Returns:
        0.
    """
    parser = argparse.ArgumentParser(prog="plan")
    parser.add_argument("--ledger", required=True, type=Path)
    path = parser.parse_args(argv).ledger
    ledger = json.loads(read_text(str(path))) if path.is_file() else {}
    today = datetime.now(UTC).date()
    rows, turn = plan(discover(("compose",)), read_roles(ROLES_DIR), ledger, today)
    print(f"rows={json.dumps(rows)}")
    print(f"planned={' '.join(turn)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
