from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.roles.applications.services.wazuh import (
    AGENT_ACTIVE_RECONNECTS,
    AGENT_TIME_RECONNECT,
    MANAGER_ROLE,
)
from utils.roles.applications.services.wazuh.agents import agent_ids, agent_key

SWARM_NODES_GROUP = "svc-swarm-node"

LOCAL_INVENTORY_HOSTS = ("localhost", "127.0.0.1")


def _manager_host(groups: dict[str, Any]) -> str:
    managers = groups.get(MANAGER_ROLE)
    if not managers:
        raise AnsibleError(
            f"wazuh_agent: the inventory group '{MANAGER_ROLE}' has no host; "
            "add the host that runs the Wazuh manager to it."
        )
    return str(managers[0])


class LookupModule(LookupBase):
    """
    Args:
        terms: inventory hosts; none means the current one.

    Returns:
        One ``{id, name, key, time_reconnect, active_window}`` per host, the
        Wazuh agent entry the manager pre-registers and the host's agent
        writes to its ``client.keys``, so both sides read it from here.
        ``id`` and ``key`` come from :mod:`utils.roles.applications.services.wazuh.agents`:
        the manager's host keeps ``001`` and the vault key, every swarm node
        derives its own. ``name`` is
        ``DOMAIN_PRIMARY`` when the inventory host is local (dev and CI name
        their only host ``localhost``, which says nothing in the dashboard),
        otherwise ``inventory_hostname``. ``time_reconnect`` is the agent's
        reconnect interval in seconds. ``active_window`` is
        ``AGENT_ACTIVE_RECONNECTS`` such intervals in seconds: how long the
        manager's deploy waits for the agent to become Active, and how long a
        disconnect may last before the agent health check alerts.

    Raises:
        AnsibleError: no host is in the ``web-app-wazuh`` inventory group.
    """

    def run(
        self,
        terms: list[Any],
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        groups = vars_["groups"]
        manager_host = _manager_host(groups)
        hosts = [str(t) for t in terms] if terms else [str(vars_["inventory_hostname"])]
        ids = agent_ids(
            [*hosts, *(groups.get(SWARM_NODES_GROUP) or []), manager_host], manager_host
        )
        vault_key = lookup_loader.get(
            "config", loader=self._loader, templar=self._templar
        ).run([MANAGER_ROLE, "secrets.credentials.agent_key"], variables=vars_)[0]
        primary = str(self._templar.template(vars_["DOMAIN_PRIMARY"]))
        return [
            {
                "id": ids[host],
                "name": primary if host in LOCAL_INVENTORY_HOSTS else host,
                "key": agent_key(vault_key, host, manager_host),
                "time_reconnect": AGENT_TIME_RECONNECT,
                "active_window": AGENT_TIME_RECONNECT * AGENT_ACTIVE_RECONNECTS,
            }
            for host in hosts
        ]
