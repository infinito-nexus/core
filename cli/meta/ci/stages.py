from __future__ import annotations

import os
from typing import TYPE_CHECKING

from cli.meta.roles.applications.complexity.cli import parse_lifecycles
from utils.github.variant import selection
from utils.roles import lifecycle
from utils.roles.display import display_names
from utils.roles.validation.invokable import dropped_by_lifecycle

if TYPE_CHECKING:
    from collections.abc import Container, Mapping


def manual_run() -> bool:
    return os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"


def _deployed(lifecycles: str) -> set[str]:
    """
    Args:
        lifecycles: the run's lifecycle envelope, empty for its default.

    Returns:
        the stages the discovery query keeps under it.
    """
    return set(
        parse_lifecycles([lifecycles or lifecycle.envelope()])
        or lifecycle.tested_lifecycles()
    )


def dropped(tokens: str, lifecycles: str) -> dict[str, str]:
    """
    Args:
        tokens: selection tokens, of one line or of several.
        lifecycles: the run's lifecycle envelope, empty for its default.

    Returns:
        role id -> stage of every role *tokens* name that the stage filter of
        the discovery query drops, in the order given.
    """
    pins = selection.parse_list(display_names().decode_list(tokens))
    return dropped_by_lifecycle(selection.names(pins).split(), _deployed(lifecycles))


def without(tokens: str, roles: Container[str]) -> str:
    """
    Args:
        tokens: selection tokens of one line.
        roles: role ids to take off it.

    Returns:
        the tokens that name none of *roles*.
    """
    return " ".join(
        token
        for token in display_names().decode_list(tokens).split()
        if selection.parse(token).app not in roles
    )


def report(roles: Mapping[str, str], lifecycles: str) -> str:
    """
    Args:
        roles: role id -> stage, as :func:`dropped` returns them.
        lifecycles: the run's lifecycle envelope, empty for its default.

    Returns:
        one sentence naming every role, its stage and the stages deployed.
    """
    named = ", ".join(f"{role} ({stage})" for role, stage in roles.items())
    return (
        f"not deployed: {named}; the lifecycles of this run are "
        f"{' '.join(sorted(_deployed(lifecycles)))}"
    )


def refusal(roles: Mapping[str, str], lifecycles: str) -> str:
    """
    Args:
        roles: role id -> stage, as :func:`dropped` returns them.
        lifecycles: the run's lifecycle envelope, empty for its default.

    Returns:
        :func:`report` with the stages to add to the ``lifecycles`` input and
        the value it then holds.
    """
    missing = set(roles.values())
    return (
        f"{report(roles, lifecycles)}; add {' '.join(sorted(missing))} to the "
        f"input lifecycles: "
        f"{' '.join(sorted(_deployed(lifecycles) | missing))}"
    )


def refuse(tokens: str, lifecycles: str) -> None:
    """
    Args:
        tokens: selection tokens a person named.
        lifecycles: the run's lifecycle envelope, empty for its default.

    Raises:
        SystemExit: the stage filter drops a role *tokens* name.
    """
    roles = dropped(tokens, lifecycles)
    if roles:
        raise SystemExit(refusal(roles, lifecycles))
