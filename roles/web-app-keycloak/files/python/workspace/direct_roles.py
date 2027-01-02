"""The client roles of a workspace that a person holds beside the role group.

Keycloak 26.8.4 answers for an account of its own from the user cache, which
leaves out the groups of an organization, so a role that comes from a role group
alone never reaches the token. A directory account bypasses that cache.

Exports:
    hold: makes a member hold exactly the given roles of a workspace directly.
    place_directly: gives a member the role directly unless a directory holds the account.
    align: makes the direct roles of every member follow the role groups and
        takes them from whoever left the workspace.
    HOLDERS: the attribute of an organization that lists who holds one.
"""

from __future__ import annotations

import sys

from invites import write_attributes
from keycloak_admin import KeycloakError, KeycloakHTTPError, ServiceAccount
from organization import alias, role_name
from workspaces import KEYCLOAK_ID, Log, Workspace, change

HOLDERS = "workspace.direct"
NOT_FOUND = 404


def held_directly(
    kc: ServiceAccount, ws: Workspace, user_id: str
) -> dict[str, tuple[str, dict]]:
    """
    Args:
        kc: client.
        ws: the workspace.
        user_id: a user.

    Returns:
        The roles of this workspace the user holds directly, each with the id of
        its client and its representation.
    """
    mapped, _ = kc.call("GET", f"users/{user_id}/role-mappings")
    prefix = role_name(ws.workspace, "")
    return {
        entry["name"].removeprefix(prefix): (client["id"], entry)
        for client in (mapped.get("clientMappings") or {}).values()
        for entry in client["mappings"]
        if entry["name"].startswith(prefix)
    }


def group_role(kc: ServiceAccount, ws: Workspace, role: str) -> tuple[str, dict]:
    """
    Args:
        kc: client.
        ws: the workspace.
        role: a role group.

    Returns:
        The id of the client and the representation of the client role
        ``<id>:<role>`` the group maps; a group without it raises KeycloakError.
    """
    name = role_name(ws.workspace, role)
    group = ws.role_groups[role]["id"]
    mapped, _ = kc.call("GET", f"{ws.base}/groups/{group}/role-mappings")
    for client in (mapped.get("clientMappings") or {}).values():
        for entry in client["mappings"]:
            if entry["name"] == name:
                return client["id"], entry
    raise KeycloakError(f"the group {role} of {alias(ws.workspace)} maps no role")


def hold(
    kc: ServiceAccount, ws: Workspace, user_id: str, wanted: set[str], log: Log
) -> None:
    """
    Args:
        kc: client.
        ws: the workspace.
        user_id: a member.
        wanted: the roles the member holds directly afterwards; they are given
            before any other role of this workspace is withdrawn. When a group
            of them maps no role, the others are withdrawn all the same and
            KeycloakError follows, so nobody keeps more than the groups say.
        log: sink of the change lines.
    """
    held = held_directly(kc, ws, user_id)
    broken = None
    given = {}
    for role in sorted(wanted - set(held)):
        try:
            given[role] = group_role(kc, ws, role)
        except KeycloakHTTPError:
            raise
        except KeycloakError as error:
            broken = error
    taken = {role: held[role] for role in sorted(set(held) - wanted)}
    for method, roles, done in (("POST", given, "given"), ("DELETE", taken, "taken")):
        for role, (client, entry) in roles.items():
            sent = [{"id": entry["id"], "name": entry["name"]}]
            kc.call(method, f"users/{user_id}/role-mappings/clients/{client}", sent)
            change(ws, ws.action, log, user=user_id, role=role, change=done)
    if broken:
        raise broken


def place_directly(
    kc: ServiceAccount, ws: Workspace, user_id: str, role: str, log: Log
) -> None:
    """
    Args:
        kc: client.
        ws: the workspace.
        user_id: a member.
        role: the one role the member holds. The organization names the member
            first, so a task that ends in between leaves nobody unnamed.
        log: sink of the change lines.
    """

    def edit(attributes: dict) -> None:
        attributes[HOLDERS] = sorted({*attributes.get(HOLDERS, []), user_id})

    if ws.members[user_id].get("federationLink"):
        hold(kc, ws, user_id, set(), log)
        return
    if user_id not in recorded(ws):
        write_attributes(kc, ws, edit)
    hold(kc, ws, user_id, {role}, log)


def withdraw(kc: ServiceAccount, ws: Workspace, user_id: str, log: Log) -> None:
    """
    Args:
        kc: client.
        ws: the workspace.
        user_id: somebody outside the workspace, whose account may be gone.
        log: sink of the change lines.
    """
    try:
        hold(kc, ws, user_id, set(), log)
    except KeycloakHTTPError as error:
        if error.status != NOT_FOUND:
            raise


def record(kc: ServiceAccount, ws: Workspace, holders: list[str]) -> None:
    """
    Args:
        kc: client.
        ws: the workspace.
        holders: the ids its organization names as :data:`HOLDERS` afterwards.
    """

    def edit(attributes: dict) -> None:
        attributes.pop(HOLDERS, None)
        if holders:
            attributes[HOLDERS] = holders

    if recorded(ws) != holders:
        write_attributes(kc, ws, edit)


def recorded(ws: Workspace) -> list[str]:
    """
    Args:
        ws: the workspace.

    Returns:
        The ids its organization names as :data:`HOLDERS`.
    """
    return sorted((ws.org.get("attributes") or {}).get(HOLDERS, []))


def align(kc: ServiceAccount, ws: Workspace, log: Log) -> None:
    """
    Args:
        kc: client.
        ws: the workspace. Whoever left it without its task, for example in the
            console, loses the direct role as well, before anybody gets one.
        log: sink of the change lines. A role group that maps no role and an
            account that is deleted meanwhile go to standard error and hold up
            no other member.
    """
    for user_id in filter(KEYCLOAK_ID.match, recorded(ws)):
        if user_id not in ws.members:
            withdraw(kc, ws, user_id, log)
    wanted = {
        user_id: set() if member.get("federationLink") else set(ws.roles_of(user_id))
        for user_id, member in sorted(ws.members.items())
    }
    record(kc, ws, [user_id for user_id, roles in wanted.items() if roles])
    for user_id, roles in wanted.items():
        try:
            hold(kc, ws, user_id, roles, log)
        except KeycloakError as error:
            if isinstance(error, KeycloakHTTPError) and error.status != NOT_FOUND:
                raise
            print(f"user={user_id} got no role: {error}", file=sys.stderr, flush=True)
