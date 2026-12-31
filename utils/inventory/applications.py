from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

INVENTORY_SUFFIXES = (".yml", ".yaml")


def application_maps(node: Any) -> Iterator[Mapping[str, Any]]:
    """
    Args:
        node: a parsed inventory or variables file.

    Returns:
        Every ``applications`` mapping in it, at the top as in ``host_vars``
        and below a group or a host as in an inventory file.
    """
    if not isinstance(node, Mapping):
        return
    applications = node.get("applications")
    if isinstance(applications, Mapping):
        yield applications
    for value in node.values():
        if isinstance(value, Mapping) and value is not applications:
            yield from application_maps(value)
