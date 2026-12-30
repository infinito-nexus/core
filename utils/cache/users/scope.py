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


def _identity(key: str, user: Mapping[str, Any]) -> tuple[str, Any, Any]:
    uid = user.get("uid")
    return str(user.get("username", key)), uid, user.get("gid", uid)


def validate_role_scopes(users: Mapping[str, Any], source: str) -> None:
    """
    Args:
        users: the users file root, keyed by canonical key.
        source: path of the users file, quoted in the error.

    Raises:
        ValueError: an unknown ``scope``; a container user not keyed by its
            username or ``<username>-<variant>``, whose ``accounts`` is not an
            explicit empty list, that carries ``roles``, that lacks an integer
            ``uid`` or carries a non-integer ``gid``; or two container users of
            the file sharing a username or a uid.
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
        username, uid, gid = _identity(key, user)
        if key != username and not str(key).startswith(f"{username}-"):
            raise ValueError(
                f"Container user '{key}' in {source} must be keyed '{username}', "
                f"or '{username}-<variant>' when '{username}' is another user"
            )
        if user.get("accounts") != []:
            raise ValueError(
                f"Container user '{key}' in {source} must declare accounts: []"
            )
        if user.get("roles"):
            raise ValueError(
                f"Container user '{key}' in {source} must not declare roles"
            )
        if type(uid) is not int or type(gid) is not int:
            raise ValueError(
                f"Container user '{key}' in {source} needs an integer uid "
                "(and gid, when declared) taken from its image"
            )
        clash = seen_usernames.get(username) or seen_uids.get(uid)
        if clash:
            raise ValueError(
                f"Container users '{clash}' and '{key}' in {source} share "
                "a username or a uid"
            )
        seen_usernames[username] = key
        seen_uids[uid] = key


def validate_redeclaration(
    key: str, first: Mapping[str, Any], again: Mapping[str, Any], source: str
) -> None:
    """
    Args:
        key: canonical key declared by more than one users file.
        first: the declaration loaded first.
        again: the declaration found in ``source``.
        source: path of the users file declaring ``key`` again.

    Raises:
        ValueError: either declaration is a container user and the two differ.
    """
    if (is_container_scoped(first) or is_container_scoped(again)) and first != again:
        raise ValueError(
            f"Container user '{key}' in {source} differs from its first "
            "declaration; every role declares it identically"
        )


def validate_container_overrides(
    defaults: Mapping[str, Any], overrides: Mapping[str, Any] | None
) -> None:
    """
    Args:
        defaults: every declared user, as ``get_user_defaults`` builds them.
        overrides: the inventory's ``users`` mapping.

    Raises:
        ValueError: an inventory user keyed like a container user that does
            not state ``accounts``; it would inherit the container user's
            ``accounts: []`` and stay out of the directory and the realm.
    """
    for key, override in (overrides or {}).items():
        if not is_container_scoped(defaults.get(key)):
            continue
        if isinstance(override, Mapping) and "accounts" in override:
            continue
        raise ValueError(
            f"Inventory user '{key}' overrides the container user '{key}', "
            "which holds accounts: []; state accounts explicitly or pick "
            "another key"
        )


def validate_container_keys(definitions: Mapping[str, Any]) -> None:
    """
    Args:
        definitions: every declared user, merged across all users files.

    Raises:
        ValueError: two container users share username, uid and gid; or a
            container user is not keyed by its username although no other user
            holds that key.
    """
    keys_by_identity: dict[tuple[str, Any, Any], str] = {}
    for key, user in definitions.items():
        if not is_container_scoped(user):
            continue
        identity = _identity(key, user)
        first = keys_by_identity.setdefault(identity, key)
        if first != key:
            raise ValueError(
                f"Container users '{first}' and '{key}' are the same user "
                f"{identity}; declare it under one key in every role"
            )
        if key != identity[0] and identity[0] not in definitions:
            raise ValueError(
                f"Container user '{key}' must be keyed '{identity[0]}', "
                "which no other user holds"
            )
