from __future__ import annotations

HOST_AGENT_SERVICES: frozenset[str] = frozenset({"wazuh"})


def is_host_agent_service(service_key: str) -> bool:
    """Return whether a service key is a host-agent flag, exempt from the shared, dynamic-flag and Playwright service-flag lints.

    Args:
        service_key: the top-level key in a role's meta/services.yml.
    """
    return service_key in HOST_AGENT_SERVICES
