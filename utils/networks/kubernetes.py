"""The networks block of kubernetes mode, where a role's pods share one namespace."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable


def kubernetes_networks(isolated: Iterable[str], aliases: Iterable[str] = ()) -> str:
    """
    Args:
        isolated: the internal networks the caller asks for.
        aliases: the extra names the caller asks for.

    Returns:
        The ``default`` network alone; ValueError when the caller asks for
        something a pod network does not give.
    """
    for what, names in (("internal network", isolated), ("network alias", aliases)):
        for name in names:
            raise ValueError(
                f"{what} {name!r} has no counterpart in kubernetes mode yet"
            )
    return "networks:\n  default: {}"
