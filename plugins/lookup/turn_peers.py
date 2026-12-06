"""Enumerate the internal addresses coturn may relay to on this host.

Returns the sorted ``networks.local.turn_peer`` addresses of the roles deployed
on the current host. coturn denies every non-public peer, so a media server
that clients reach only through the relay declares its pinned address there.
"""

from __future__ import annotations

import ipaddress
from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

if TYPE_CHECKING:
    from collections.abc import Sequence


def declared_peer(applications: dict[str, Any], role_id: str) -> str:
    """The ``networks.local.turn_peer`` of ``role_id``, or "" when it has none.

    Args:
        applications: the merged applications config.
        role_id: a group name of the current host.

    Raises:
        AnsibleError: the declared value is no single IPv4 address.
    """
    config = applications.get(role_id)
    networks = config.get("networks") if isinstance(config, dict) else None
    local = networks.get("local") if isinstance(networks, dict) else None
    peer = local.get("turn_peer") if isinstance(local, dict) else None
    if not peer:
        return ""
    try:
        address = ipaddress.IPv4Address(str(peer))
    except ValueError as exc:
        raise AnsibleError(
            f"turn_peers: {role_id} networks.local.turn_peer {peer!r} is no IPv4 "
            "address; coturn never relays to an internal IPv6 scope"
        ) from exc
    return str(address)


class LookupModule(LookupBase):
    def run(
        self,
        terms: Sequence[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        if terms:
            raise AnsibleError("turn_peers: takes no terms")
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=self._templar
        ).run([], variables=vars_)[0]
        peers = {
            declared_peer(applications, str(group))
            for group in vars_.get("group_names") or []
        }
        return [sorted(peer for peer in peers if peer)]
