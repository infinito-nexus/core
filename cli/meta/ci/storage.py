from __future__ import annotations

import os
from typing import TYPE_CHECKING

from humanfriendly import format_size, parse_size

from utils.annotations.message import in_github_actions
from utils.env.parser import env_setting
from utils.github.variant import selection
from utils.roles.display import display_names
from utils.roles.validation.resources import dropped_by_storage

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

_LIMIT = "INFINITO_REQUIRED_STORAGE"


def limited() -> bool:
    """
    Returns:
        whether the rows run on a hosted runner, whose storage
        ``scripts/meta/resolve/apps.sh`` holds them to.
    """
    return in_github_actions() and not os.environ.get("ACT")


def above(roles: Iterable[str]) -> dict[str, str]:
    """
    Args:
        roles: role ids of a run.

    Returns:
        role id -> declared ``min_storage`` of every role the storage limit
        drops from the matrix, in the order given.
    """
    return dropped_by_storage(roles, env_setting(_LIMIT)) if limited() else {}


def dropped(tokens: str) -> dict[str, str]:
    """
    Args:
        tokens: selection tokens, of one line or of several.

    Returns:
        :func:`above` for the roles *tokens* name.
    """
    pins = selection.parse_list(display_names().decode_list(tokens))
    return above(selection.names(pins).split())


def report(roles: Mapping[str, str]) -> str:
    """
    Args:
        roles: role id -> demand, as :func:`above` returns them.

    Returns:
        one sentence naming every role, its demand and the limit.
    """
    named = ", ".join(f"{role} (needs {demand})" for role, demand in roles.items())
    return (
        f"not deployed: {named}; one runner of this run offers "
        f"{format_size(parse_size(env_setting(_LIMIT)))} ({_LIMIT})"
    )


def refuse(tokens: str) -> None:
    """
    Args:
        tokens: selection tokens a person named.

    Raises:
        SystemExit: the storage limit drops a role *tokens* name.
    """
    roles = dropped(tokens)
    if roles:
        raise SystemExit(report(roles))
