"""What a pull tells the operator about the fork of an official role."""

from __future__ import annotations

from typing import TYPE_CHECKING

from yaml import YAMLError

from cli.contributing.role.repository.pin import CORE_KEY, PIN_FILE
from utils.cache.yaml import load_yaml_str
from utils.roles.custom import RELEASE_TAG

from .marker import describe_origin

if TYPE_CHECKING:
    from pathlib import Path

_UNREADABLE = (
    ArithmeticError,
    AttributeError,
    LookupError,
    RecursionError,
    TypeError,
    ValueError,
    YAMLError,
)


def core_release(text: str | None) -> str:
    """Args:
        text: the ``infinito.yml`` of a role repository; ``None`` for none.

    Returns:
        The core release tag it names, without the leading ``v``; empty when
        it names none.
    """
    if text is None:
        return ""
    try:
        data = load_yaml_str(text)
    except _UNREADABLE:
        return ""
    core = data.get(CORE_KEY) if isinstance(data, dict) else None
    version = core.get("version") if isinstance(core, dict) else None
    if not isinstance(version, str) or not RELEASE_TAG.fullmatch(version):
        return ""
    return version.removeprefix("v")


def core_warning(group: str, made_for: str, running: str) -> str | None:
    """Args:
        group: the forked role.
        made_for: the core release the fork names, as :func:`core_release`
            returns it.
        running: the version of the core that runs the pull.

    Returns:
        The warning a pull prints for a fork that was not made for
        *running*; ``None`` for one that was.
    """
    if made_for and made_for == running:
        return None
    if not made_for:
        return (
            f"[WARN] {group}: the fork names no core release in {PIN_FILE}, so "
            f"nothing tells whether it fits core {running}"
        )
    return (
        f"[WARN] {group}: the fork was made for core {made_for} ({PIN_FILE}), but "
        f"core {running} runs; test it before you rely on it"
    )


def kept_warning(role: Path, bundled: bool) -> str:
    """Args:
        role: a placed fork.
        bundled: whether a pull without an inventory places the official role.

    Returns:
        The warning of a pull without an inventory, which keeps *role*.
    """
    back = (
        "make roles-clean, then make roles-pull, places the official role again"
        if bundled
        else "To go back, delete its fork entry and pull with the inventory"
    )
    return (
        f"[WARN] {role.name}: kept as an inventory placed it, "
        f"{describe_origin(role)}; every check of this checkout reads the fork, "
        f"not the official role. {back}"
    )
