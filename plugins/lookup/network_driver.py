from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.networks.probe import probed_network


class LookupModule(LookupBase):
    """
    Usage:
      {{ lookup('network_driver', probe, network_role_id) }}

    Args:
      probe: the registered result of
        `container network ls --filter name=<entity> --format '{{json .}}'`.
      network_role_id: the role whose entity name names the network.

    Returns:
      The driver of the network named exactly after that entity, '' when none exists.
    """

    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        if not terms or len(terms) != 2:
            raise AnsibleError(
                "lookup('network_driver', probe, network_role_id) expects exactly 2 terms"
            )

        probe, network_role_id = terms
        try:
            network = probed_network(probe, network_role_id)
        except ValueError as exc:
            raise AnsibleError(f"lookup('network_driver'): {exc}") from exc
        if network is None:
            return [""]
        return [str(network.get("Driver", ""))]
