"""Identity of every Wazuh agent: one per host that runs one.

The manager's own host keeps agent ID ``001`` and the vault key, so a
single-host deployment registers exactly what it always did. Every other host,
a further swarm node, gets an ID and a key derived from its inventory name, so
adding or removing a node never renumbers the others and no further secret has
to be stored.
"""

from __future__ import annotations

import hashlib
import hmac

from utils.roles.applications.services.wazuh import AGENT_ID

NODE_ID_BASE = 1000
NODE_ID_SPACE = 90000


def agent_id(host: str, manager_host: str) -> str:
    """Return the agent ID of *host*.

    Args:
        host: the inventory host that runs the agent.
        manager_host: the inventory host that runs the manager.

    Returns:
        ``AGENT_ID`` for the manager's host, otherwise a stable number from
        ``NODE_ID_BASE`` on, taken from the SHA-256 of the host name.
    """
    if host == manager_host:
        return AGENT_ID
    digest = int(hashlib.sha256(host.encode()).hexdigest()[:12], 16)
    return str(NODE_ID_BASE + digest % NODE_ID_SPACE)


def agent_key(vault_key: str, host: str, manager_host: str) -> str:
    """Return the agent key of *host*.

    Args:
        vault_key: ``web-app-wazuh``'s ``secrets.credentials.agent_key``.
        host: the inventory host that runs the agent.
        manager_host: the inventory host that runs the manager.

    Returns:
        *vault_key* for the manager's host, otherwise the HMAC-SHA256 of the
        host name under *vault_key*, 64 hex characters like the vault key.
    """
    if host == manager_host:
        return vault_key
    return hmac.new(vault_key.encode(), host.encode(), hashlib.sha256).hexdigest()


def agent_ids(hosts: list[str], manager_host: str) -> dict[str, str]:
    """Return the agent ID of every host, refusing two hosts on one ID.

    Args:
        hosts: every inventory host that runs an agent.
        manager_host: the inventory host that runs the manager.

    Raises:
        ValueError: two hosts derive the same ID; rename one of them.
    """
    ids: dict[str, str] = {}
    owners: dict[str, str] = {}
    for host in sorted(set(hosts)):
        derived = agent_id(host, manager_host)
        if derived in owners:
            raise ValueError(
                f"Wazuh agents of hosts '{owners[derived]}' and '{host}' derive the "
                f"same ID {derived}; rename one of the hosts"
            )
        owners[derived] = host
        ids[host] = derived
    return ids
