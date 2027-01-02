"""Filter ``swarm_gwbridge_action``: what a node's ``docker_gwbridge`` needs
for the flavor ``NETWORK_IP_FAMILIES`` selects."""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleFilterError

from utils.networks.gwbridge import gateway_action


def swarm_gwbridge_action(probe: Any, ipv6_active: Any) -> str:
    """``replace``, ``create`` or empty, as :func:`utils.networks.gwbridge.gateway_action` decides.

    Args:
        probe: the stdout of ``container network ls --filter
            name=^docker_gwbridge$ --format {{.IPv6}}``.
        ipv6_active: ``NETWORK_IPV6_ACTIVE``.
    """
    if not isinstance(ipv6_active, bool):
        raise AnsibleFilterError(
            f"swarm_gwbridge_action: ipv6_active must be a boolean, got {ipv6_active!r}"
        )
    try:
        return gateway_action(str(probe).strip(), ipv6_active)
    except ValueError as exc:
        raise AnsibleFilterError(f"swarm_gwbridge_action: {exc}") from exc


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {"swarm_gwbridge_action": swarm_gwbridge_action}
