from __future__ import annotations

from typing import Any


def need(instance: dict[str, Any], path: str) -> Any:
    """
    Args:
        instance: the merged ``service_provider`` mapping.
        path: dotted key, e.g. ``legal.vat_id``.

    Returns:
        The value at ``path``.

    Raises:
        KeyError: a segment of ``path`` is missing, naming the whole key.
    """
    node: Any = instance
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(f"service_provider.{path} is not set")
        node = node[part]
    return node


def text(instance: dict[str, Any], path: str) -> str:
    """
    Args:
        instance: the merged ``service_provider`` mapping.
        path: dotted key of a string value.

    Returns:
        The stripped string, empty when the inventory leaves the part out.

    Raises:
        KeyError: the key is missing.
        TypeError: the value is no string, naming the key.
    """
    value = need(instance, path)
    if not isinstance(value, str):
        raise TypeError(f"service_provider.{path} must be a string")
    return value.strip()


def address_lines(address: dict[str, Any]) -> list[str]:
    """
    Args:
        address: mapping with ``street``, ``postal_code``, ``city`` and ``country``.

    Returns:
        The postal lines, empty parts left out.
    """
    lines = [
        str(address["street"]).strip(),
        f"{str(address['postal_code']).strip()} {str(address['city']).strip()}".strip(),
        str(address["country"]).strip(),
    ]
    return [line for line in lines if line]
