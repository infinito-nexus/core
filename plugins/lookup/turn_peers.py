"""Enumerate the internal addresses coturn may relay to on this host.

Without terms, returns the sorted TURN peer addresses of the roles deployed on
the current host. With role ids as terms, returns the TURN peer address of each
of them. coturn denies every non-public peer, so a media server that clients
reach only through the relay declares ``networks.local.turn_peer_host``, the
host number of its pinned address inside its own ``networks.local.subnet``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.networks.address import subnet_host

if TYPE_CHECKING:
    from collections.abc import Sequence


def declared_peer(applications: dict[str, Any], role_id: str) -> str:
    """The TURN peer address of ``role_id``, or "" when it declares none.

    Args:
        applications: the merged applications config.
        role_id: a role id.

    Raises:
        AnsibleError: ``turn_peer_host`` is no host of the role's IPv4
            ``networks.local.subnet``.
    """
    config = applications.get(role_id)
    networks = config.get("networks") if isinstance(config, dict) else None
    local = networks.get("local") if isinstance(networks, dict) else None
    if not isinstance(local, dict) or "turn_peer_host" not in local:
        return ""
    try:
        return subnet_host(str(local.get("subnet")), local["turn_peer_host"])
    except (TypeError, ValueError) as exc:
        raise AnsibleError(
            f"turn_peers: {role_id} networks.local.turn_peer_host: {exc}; coturn "
            "relays only to an IPv4 host of the role's own subnet"
        ) from exc


class LookupModule(LookupBase):
    def run(
        self,
        terms: Sequence[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=self._templar
        ).run([], variables=vars_)[0]
        if terms:
            peers = [declared_peer(applications, str(term)) for term in terms]
            missing = [
                str(term) for term, peer in zip(terms, peers, strict=True) if not peer
            ]
            if missing:
                raise AnsibleError(
                    f"turn_peers: {', '.join(missing)} declare no "
                    "networks.local.turn_peer_host"
                )
            return peers
        deployed = {
            declared_peer(applications, str(group))
            for group in vars_.get("group_names") or []
        }
        return [sorted(peer for peer in deployed if peer)]
