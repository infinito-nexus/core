from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.networks.probe import network_labels, probed_network


class LookupModule(LookupBase):
    """
    Usage:
      {{ lookup('network_label', probe, network_role_id, label) }}

    Args:
      probe: the registered result of
        `container network ls --filter name=<entity> --format '{{json .}}'`.
      network_role_id: the role whose entity name names the network.
      label: the label key to read.

    Returns:
      The value of that label on the network named exactly after that entity,
      '' when the network or the label is absent.
    """

    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        if not terms or len(terms) != 3:
            raise AnsibleError(
                "lookup('network_label', probe, network_role_id, label) "
                "expects exactly 3 terms"
            )

        probe, network_role_id, label = terms
        try:
            network = probed_network(probe, network_role_id)
        except ValueError as exc:
            raise AnsibleError(f"lookup('network_label'): {exc}") from exc
        if network is None:
            return [""]
        return [network_labels(network).get(str(label), "")]
