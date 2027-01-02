"""
Env:
    KC_URL: Keycloak base URL.
    KC_REALM: the platform realm.
    KC_CLIENT_ID: the client ``workspace-members``.
    KC_CLIENT_SECRET_FILE: file holding that client's secret.
    WORKSPACES: the workspace ids, lowercase UUIDs separated by commas, each
        once and at most MOST of them.

Output: one line per workspace in the order of WORKSPACES, the membership line of
``members.py list``, ``{"workspace":"<id>","absent":true}`` without a marked
organization or ``{"workspace":"<id>","failed":true}`` when it could not be read,
whose reason goes to standard error; then the counts as the last line,
``{"workspaces":3,"answered":1,"absent":1,"failed":1}``.
Exit: 0 at least one workspace was read or is absent, 1 otherwise.
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from members import ERRORS, FAILED
from organization import validate
from workspaces import Workspace, absent_line, service_account

if TYPE_CHECKING:
    from collections.abc import Iterator

    from keycloak_admin import ServiceAccount

MOST = 200
READERS = 4
OUTCOMES = ("answered", "absent", "failed")


def wanted(value: str) -> list[str]:
    """
    Args:
        value: WORKSPACES.

    Returns:
        The workspace ids; an id that is no lowercase UUID, comes twice or
        exceeds MOST raises ValueError.
    """
    ids = [validate(workspace) for workspace in value.split(",")]
    if len(set(ids)) != len(ids):
        raise ValueError("WORKSPACES names a workspace twice")
    if len(ids) > MOST:
        raise ValueError(f"WORKSPACES names more than {MOST} workspaces")
    return ids


def ask(kc: ServiceAccount, workspace: str) -> tuple[str, str]:
    """
    Args:
        kc: client.
        workspace: the workspace id.

    Returns:
        One of OUTCOMES and the line of the workspace, so that a broken
        workspace keeps no other one from its answer.
    """
    try:
        found = Workspace.load(kc, workspace, "list")
    except ERRORS as error:
        print(f"memberships.py: {workspace} {error}", file=sys.stderr, flush=True)
        line = json.dumps(
            {"workspace": workspace, "failed": True}, separators=(",", ":")
        )
        return "failed", line
    if found is None:
        return "absent", absent_line(workspace)
    return "answered", found.line()


def answers(kc: ServiceAccount, workspaces: list[str]) -> Iterator[tuple[str, str]]:
    """
    Args:
        kc: client.
        workspaces: the workspace ids.

    Yields:
        What :func:`ask` returns for each, in their order, READERS at a time.
    """
    with ThreadPoolExecutor(READERS) as readers:
        yield from readers.map(lambda workspace: ask(kc, workspace), workspaces)


def main(env: dict[str, str]) -> int:
    """
    Args:
        env: the task environment.

    Returns:
        The exit status.
    """
    counts: Counter[str] = Counter()
    try:
        workspaces = wanted(env["WORKSPACES"])
        for outcome, line in answers(service_account(env), workspaces):
            counts[outcome] += 1
            print(line, flush=True)
    except ERRORS as error:
        print(f"memberships.py: failed {error}", file=sys.stderr)
        return FAILED
    summary = {"workspaces": len(workspaces)} | {key: counts[key] for key in OUTCOMES}
    print(json.dumps(summary, separators=(",", ":")))
    return FAILED if counts["failed"] == len(workspaces) else 0


if __name__ == "__main__":
    sys.exit(main(dict(os.environ)))
