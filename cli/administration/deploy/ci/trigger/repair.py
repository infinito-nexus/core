from __future__ import annotations

from typing import TYPE_CHECKING

from utils.github.variant import selection
from utils.github.variant.axes import ARCHITECTURES, DISTROS, FILESYSTEMS, MODES

if TYPE_CHECKING:
    from collections.abc import Callable

_VALUES = {
    "mode": MODES,
    "network": selection.NETWORK_WORDS,
    "distro": DISTROS,
    "filesystem": FILESYSTEMS,
    "architecture": ARCHITECTURES,
    "vpn": (True, False),
}


def _with(pin: selection.Pin, axis: str, value: object) -> str:
    """Args:
    pin: the token, taken apart.
    axis: the axis to change.
    value: its new value, ``None`` to release it.

    Returns:
        the token with that one axis changed.
    """
    return selection.describe(pin._replace(**{axis: value}))


def _culprit(pin: selection.Pin, deploys: Callable[[str], bool]) -> str | None:
    """Args:
    pin: a token that cannot deploy.
    deploys: whether one token can deploy on the branch.

    Returns:
        the first pinned axis whose release alone lets the token deploy, or
        ``None`` when no single axis does.
    """
    for axis in _VALUES:
        if getattr(pin, axis) is not None and deploys(_with(pin, axis, None)):
            return axis
    return None


def _nearest(pin: selection.Pin, axis: str, deploys: Callable[[str], bool]) -> str:
    """Args:
    pin: a token that cannot deploy.
    axis: the axis its pinned value broke.
    deploys: whether one token can deploy on the branch.

    Returns:
        the token with the first declared value of *axis* that deploys, or
        ``""`` when none does.
    """
    candidates = (
        _with(pin, axis, value)
        for value in _VALUES[axis]
        if value != getattr(pin, axis)
    )
    return next((token for token in candidates if deploys(token)), "")


def line(priority: str, deploys: Callable[[str], bool]) -> tuple[str, list[str]]:
    """Args:
    priority: the priority line.
    deploys: whether one token can deploy on the branch.

    Returns:
        the line, sorted and deduplicated, with every token one pinned axis
        broke remapped to that axis' nearest deployable value or dropped when
        none deploys, and one ``remapped``/``dropped`` report per change.
        Any other token stays for the validation to refuse.
    """
    kept: list[str] = []
    reports: list[str] = []
    for token in priority.split():
        pin = selection.parse(token)
        axis = None if deploys(token) else _culprit(pin, deploys)
        if axis is None:
            kept.append(token)
            continue
        nearest = _nearest(pin, axis, deploys)
        if nearest:
            kept.append(nearest)
            reports.append(f"remapped {token} -> {nearest}")
        else:
            reports.append(f"dropped {token}: no {axis} value deploys on this branch")
    return " ".join(sorted(set(kept))), reports
