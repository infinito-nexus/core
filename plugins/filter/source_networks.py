from __future__ import annotations

import ipaddress
from typing import Any

from ansible.errors import AnsibleFilterError


def source_networks(networks: Any, config_path: str, reported_as: str) -> list[str]:
    """Return declared client networks as nginx ``allow`` or ``geo`` operands.

    Args:
        networks: the value at ``config_path``, a list of IPv4 or IPv6
            addresses and CIDR blocks.
        config_path: the dotted config path an error names.
        reported_as: the name an error starts with.

    Returns:
        Each entry in CIDR notation, in declared order and without duplicates.
        An empty list stands for no restriction.

    Raises:
        AnsibleFilterError: the value is not a list, or an entry is not an
            address or a CIDR block without host bits.
    """
    if not isinstance(networks, (list, tuple)):
        raise AnsibleFilterError(
            f"{reported_as}: {config_path} must be a list of addresses or "
            f"CIDR blocks, got {type(networks).__name__}: {networks!r}"
        )

    resolved: list[str] = []
    for entry in networks:
        if not isinstance(entry, str) or not entry.strip():
            raise AnsibleFilterError(
                f"{reported_as}: {config_path} entry {entry!r} is not an "
                "address or a CIDR block"
            )
        try:
            parsed = ipaddress.ip_network(entry.strip(), strict=True)
        except ValueError as exc:
            raise AnsibleFilterError(
                f"{reported_as}: {config_path} entry {entry!r} is not an "
                f"address or a CIDR block without host bits: {exc}"
            ) from exc
        if getattr(parsed.network_address, "scope_id", None):
            raise AnsibleFilterError(
                f"{reported_as}: {config_path} entry {entry!r} carries an "
                "IPv6 scope ID, which nginx allow/deny does not accept"
            )
        network = str(parsed)
        if network not in resolved:
            resolved.append(network)
    return resolved


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {"source_networks": source_networks}
