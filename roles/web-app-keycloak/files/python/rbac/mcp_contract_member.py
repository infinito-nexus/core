"""
Env:
    KC_URL: Keycloak base URL reachable from the network namespace the script runs in.
    KC_PID: host PID of the Keycloak container, whose environment holds the admin credentials.
    KC_REALM: realm holding the client, its service account and the groups.

Stdin: JSON ``{"client": "<clientId>", "groups": ["/<root>/<app>/mcp", ...]}``.

Output: one ``joined group <path>``, ``left group <path>`` or ``missing group <path>``
line per group, then ``summary changed=<n>``; ``failed <error>`` on a failure.
Exit: 0 the service account holds exactly the listed mcp groups, 1 otherwise.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.parse
from pathlib import Path

from keycloak_admin import (
    PAGE,
    Keycloak,
    KeycloakError,
    KeycloakHTTPError,
    container_credentials,
)

ERRORS = (KeycloakError, OSError, KeyError, TypeError, ValueError)
ROLE = "mcp"
NOT_FOUND = 404


def is_mcp_group(path: str) -> bool:
    """
    Args:
        path: full path of a group.

    Returns:
        Whether the path is the mcp role group of one application, ``/<root>/<app>/mcp``.
    """
    parts = path.split("/")
    return len(parts) == 4 and parts[0] == "" and all(parts[1:3]) and parts[3] == ROLE


def plan(wanted: list[str], held: list[str]) -> tuple[list[str], list[str]]:
    """
    Args:
        wanted: the mcp group paths the service account holds afterwards.
        held: the paths of every group it holds now.

    Returns:
        The wanted paths it does not hold yet, and the held mcp group paths it must leave.
    """
    join = sorted(set(wanted) - set(held))
    leave = sorted(path for path in set(held) - set(wanted) if is_mcp_group(path))
    return join, leave


def service_account(kc: Keycloak, client_id: str) -> str:
    """
    Args:
        kc: client.
        client_id: clientId of the confidential client.

    Returns:
        The user id of its service account.
    """
    query = urllib.parse.urlencode({"clientId": client_id, "search": "false"})
    found, _ = kc.call("GET", f"clients?{query}")
    matching = [c["id"] for c in found if c["clientId"] == client_id]
    if len(matching) != 1:
        raise KeycloakError(f"the realm holds no single client {client_id}")
    account, _ = kc.call("GET", f"clients/{matching[0]}/service-account-user")
    return account["id"]


def held_groups(kc: Keycloak, user_id: str) -> dict[str, str]:
    """
    Args:
        kc: client.
        user_id: the user.

    Returns:
        Path to id of every group the user is a direct member of.
    """
    found: list[dict] = []
    while True:
        query = urllib.parse.urlencode(
            {"first": len(found), "max": PAGE, "briefRepresentation": "true"}
        )
        page, _ = kc.call("GET", f"users/{user_id}/groups?{query}")
        found.extend(page)
        if len(page) < PAGE:
            return {group["path"]: group["id"] for group in found}


def group_id(kc: Keycloak, path: str) -> str | None:
    """
    Args:
        kc: client.
        path: full path of a group.

    Returns:
        The group's id, or None when the realm holds no group at that path.
    """
    try:
        group, _ = kc.call(
            "GET", "group-by-path/" + urllib.parse.quote(path.lstrip("/"), safe="/")
        )
    except KeycloakHTTPError as error:
        if error.status == NOT_FOUND:
            return None
        raise
    return group["id"]


def converge(kc: Keycloak, client_id: str, wanted: list[str]) -> list[str]:
    """
    Args:
        kc: client.
        client_id: clientId whose service account is converged.
        wanted: the mcp group paths it holds afterwards.

    Returns:
        One ``joined``, ``left`` or ``missing`` line per group.
    """
    user_id = service_account(kc, client_id)
    held = held_groups(kc, user_id)
    join, leave = plan(wanted, list(held))
    lines = []
    for path in join:
        target = group_id(kc, path)
        if target is None:
            lines.append(f"missing group {path}")
            continue
        kc.call("PUT", f"users/{user_id}/groups/{target}")
        lines.append(f"joined group {path}")
    for path in leave:
        kc.call("DELETE", f"users/{user_id}/groups/{held[path]}")
        lines.append(f"left group {path}")
    return lines


def main() -> int:
    env = os.environ
    try:
        kc = Keycloak(
            env["KC_URL"],
            env["KC_REALM"],
            *container_credentials(Path("/proc") / env["KC_PID"] / "environ"),
        )
        request = json.load(sys.stdin)
        lines = converge(kc, request["client"], request["groups"])
    except ERRORS as error:
        print(f"failed {error}")
        return 1
    for line in lines:
        print(line)
    changes = [line for line in lines if not line.startswith("missing ")]
    print(f"summary changed={len(changes)}")
    return 1 if len(changes) != len(lines) else 0


if __name__ == "__main__":
    sys.exit(main())
