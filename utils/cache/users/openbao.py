from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from utils.openbao_client import (
    OpenBaoError,
    Reference,
    parse_reference,
    session_client,
)

USERS_KEY = "users"
USER_REFERENCE_FIELDS = ("password", "email", "firstname", "lastname")
MAILBOX_POLICY_MOVED_EMAIL_FIELD = "secondary_email"


def _collect_user_references(
    node: Any, parts: tuple[str, ...], found: list[tuple[tuple[str, ...], Reference]]
) -> None:
    if len(parts) > 1:
        name = ".".join(parts)
        reference = parse_reference(node, name)
        if reference is not None:
            if len(parts) != 3 or parts[2] not in (
                *USER_REFERENCE_FIELDS,
                MAILBOX_POLICY_MOVED_EMAIL_FIELD,
            ):
                raise OpenBaoError(
                    f"{name}: only the {', '.join(USER_REFERENCE_FIELDS)} fields of "
                    "users.<name> may hold an OpenBao reference"
                )
            found.append((parts, reference))
            return
    if isinstance(node, Mapping):
        for key, child in node.items():
            _collect_user_references(child, (*parts, str(key)), found)
    elif isinstance(node, list):
        for index, child in enumerate(node):
            _collect_user_references(child, (*parts, str(index)), found)


def user_references(
    value: Any, path: tuple[str, ...] = ()
) -> list[tuple[tuple[str, ...], Reference]]:
    """
    Args:
        value: what ``users.<path>`` holds: the whole users mapping for ``()``,
            one user for ``(<name>,)`` or a field of one below it.
        path: the keys below ``users`` that lead to ``value``.

    Returns:
        The full key path and the reference of every ``users.<name>.<field>``
        of ``USER_REFERENCE_FIELDS`` below ``value`` that holds an OpenBao
        reference; any other users field holding one is refused with its
        dotted name.
    """
    found: list[tuple[tuple[str, ...], Reference]] = []
    _collect_user_references(value, (USERS_KEY, *path), found)
    return found


CLEAN_USERS_LIMIT = 4096
_CLEAN_USERS: dict[tuple[int, tuple[str, ...]], Any] = {}


def _replace(node: Any, keys: tuple[str, ...], value: Any) -> Any:
    if not keys:
        return value
    return {**node, keys[0]: _replace(node[keys[0]], keys[1:], value)}


def resolve_users(value: Any, path: tuple[str, ...], environ: Mapping[str, str]) -> Any:
    """
    Args:
        value: see ``user_references``.
        path: see ``user_references``.
        environ: see ``session_client``.

    Returns:
        ``value`` with the reference of every ``users.<name>.<field>`` of
        ``USER_REFERENCE_FIELDS`` below it replaced by the field it names;
        ``value`` itself when it holds none.
    """
    key = (id(value), path)
    if _CLEAN_USERS.get(key) is value:
        return value
    found = user_references(value, path)
    if not found:
        if len(_CLEAN_USERS) >= CLEAN_USERS_LIMIT:
            _CLEAN_USERS.clear()
        _CLEAN_USERS[key] = value
        return value
    resolved = value
    for parts, reference in found:
        name = ".".join(parts)
        try:
            secret = session_client(environ).read(reference)
        except OpenBaoError as exc:
            raise OpenBaoError(f"credential {name}: {exc}") from None
        resolved = _replace(resolved, parts[1 + len(path) :], secret)
    return resolved
