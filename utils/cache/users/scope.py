from __future__ import annotations

from collections.abc import Mapping
from typing import Any

CONTAINER_SCOPE = "container"
USER_SCOPES = frozenset({CONTAINER_SCOPE})


def is_container_scoped(user: Any) -> bool:
    """
    Args:
        user: one user entry, raw from ``meta/users.yml`` or merged.

    Returns:
        Whether the entry declares ``scope: container``.
    """
    return isinstance(user, Mapping) and user.get("scope") == CONTAINER_SCOPE


def validate_role_scopes(role: str, users: Mapping[str, Any], source: str) -> None:
    """
    Args:
        role: name of the role directory that owns ``users``.
        users: the users file root, keyed by canonical key.
        source: path of the users file, quoted in the error.

    Raises:
        ValueError: an unknown ``scope``; a container user whose key does not
            start with ``<role>-``, whose ``accounts`` is not an explicit empty
            list, that carries ``roles``, that lacks an integer ``uid`` or
            carries a non-integer ``gid``; or two container users of the role
            sharing a username or a uid.
    """
    seen_usernames: dict[str, Any] = {}
    seen_uids: dict[int, Any] = {}
    for key, user in users.items():
        if not isinstance(user, Mapping) or "scope" not in user:
            continue
        scope = user["scope"]
        if scope not in USER_SCOPES:
            raise ValueError(
                f"User '{key}' in {source} declares scope={scope!r}; "
                f"allowed: {sorted(USER_SCOPES)}"
            )
        if not str(key).startswith(f"{role}-"):
            raise ValueError(
                f"Container user '{key}' in {source} must be keyed '{role}-<username>'"
            )
        if user.get("accounts") != []:
            raise ValueError(
                f"Container user '{key}' in {source} must declare accounts: []"
            )
        if user.get("roles"):
            raise ValueError(
                f"Container user '{key}' in {source} must not declare roles"
            )
        uid = user.get("uid")
        gid = user.get("gid", uid)
        if type(uid) is not int or type(gid) is not int:
            raise ValueError(
                f"Container user '{key}' in {source} needs an integer uid "
                "(and gid, when declared) taken from its image"
            )
        username = str(user.get("username", key))
        clash = seen_usernames.get(username) or seen_uids.get(uid)
        if clash:
            raise ValueError(
                f"Container users '{clash}' and '{key}' in {source} share "
                "a username or a uid"
            )
        seen_usernames[username] = key
        seen_uids[uid] = key
