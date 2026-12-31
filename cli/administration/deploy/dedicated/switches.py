from __future__ import annotations

from itertools import pairwise
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

EXTRA_VARS_FLAGS = ("-e", "--extra-vars")


def switched_off(ansible_args: Sequence[str]) -> set[str]:
    """
    Args:
        ansible_args: the arguments handed to ansible-playbook.

    Returns:
        The names whose last ``-e NAME=VALUE`` is ``false``.
    """
    states: dict[str, str] = {}
    for flag, value in pairwise(ansible_args):
        name, assigned, state = value.partition("=")
        if flag in EXTRA_VARS_FLAGS and assigned:
            states[name] = state.lower()
    return {name for name, state in states.items() if state == "false"}
