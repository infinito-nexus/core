from __future__ import annotations

from utils.roles.applications.wazuh.agents import (
    agent_sources,
    alternative_names,
    mesh_addresses,
    served_hosts,
    watched_hosts,
)


def wazuh_agent_sources(results: list[dict]) -> dict[str, list[str]]:
    """
    Args:
        results: the loop results of ``getent ahosts`` over the inventory.

    Returns:
        The addresses the agent port answers, per ``ipv4`` and ``ipv6``.
    """
    return agent_sources(result["stdout"] for result in results)


class FilterModule:
    def filters(self):
        return {
            "wazuh_agent_sources": wazuh_agent_sources,
            "wazuh_alternative_names": alternative_names,
            "wazuh_mesh_addresses": mesh_addresses,
            "wazuh_served_hosts": served_hosts,
            "wazuh_watched_hosts": watched_hosts,
        }
