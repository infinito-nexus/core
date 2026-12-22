from __future__ import annotations

import json
from typing import Any

from utils.roles.entity.name import entity_name


def probed_network(probe: Any, network_role_id: str) -> dict[str, Any] | None:
    """
    Args:
        probe: the registered result of the listing; a skipped one lists nothing.
        network_role_id: the role whose entity name names the network.

    Returns:
        The listing entry of the network named exactly after that entity,
        None when none exists.

    Raises:
        ValueError: a line of the listing is no JSON.
    """
    name = entity_name(str(network_role_id))
    lines = probe.get("stdout_lines") if isinstance(probe, dict) else None
    for line in lines or []:
        try:
            network = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"unparsable probe line {line!r}") from exc
        if network.get("Name") == name:
            return network
    return None


def network_labels(network: dict[str, Any]) -> dict[str, str]:
    """
    Args:
        network: a listing entry, whose ``Labels`` is ``k=v`` pairs joined by commas.

    Returns:
        Label key -> value.
    """
    labels: dict[str, str] = {}
    for pair in str(network.get("Labels") or "").split(","):
        key, sep, value = pair.partition("=")
        if sep:
            labels[key.strip()] = value
    return labels
