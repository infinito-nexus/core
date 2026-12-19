"""Lookup ``address_plan``: the networks of the deployment's address plan.

    {{ lookup('address_plan', 'role', index) }}
    {{ lookup('address_plan', 'role', index, prefixlen) }}
    {{ lookup('address_plan', 'blocks') }}
    {{ lookup('address_plan', 'swarm_gwbridge') }}

Args:
    role: the networks of the role network with ``index``; without
        ``prefixlen`` its IPv4 network is the whole /24 slot, with one it is
        the start of the slot, like a /28, as ``networks.local`` declares it.
    blocks: the fixed /52 and /56 blocks of the deployment ULA.
    swarm_gwbridge: the IPv6 /64 of every Swarm node's ``docker_gwbridge``.

Returns:
    ``role``: ``{'ipv4': CIDR, 'ipv6': CIDR}``, the slot of
    ``NETWORK_ROLE_INDEX_POOL`` and the /64 of the role /52 of
    ``NETWORK_ULA_PREFIX``. ``blocks``: block name to CIDR.
    ``swarm_gwbridge``: the first /64 of the ``swarm`` block. While
    ``NETWORK_ULA_PREFIX`` is empty, which only the ``legacy`` flavor allows,
    ``ipv6`` and ``swarm_gwbridge`` are empty and ``blocks`` holds nothing.
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase
from ansible.template import trust_as_template

from utils.networks.plan import (
    role_ipv4_network,
    role_ipv6_network,
    swarm_gwbridge_ipv6_network,
    ula_blocks,
)

_POOL = "NETWORK_ROLE_INDEX_POOL"
_ULA = "NETWORK_ULA_PREFIX"
_USAGE = (
    "lookup('address_plan', 'role', index[, prefixlen]), "
    "lookup('address_plan', 'blocks') or lookup('address_plan', 'swarm_gwbridge')"
)


def _variable(templar: Any, variables: dict[str, Any], name: str) -> str:
    if name not in variables or variables[name] is None:
        raise AnsibleError(f"address_plan: {name} is not defined")
    text = str(variables[name]).strip()
    if "{{" in text and templar is not None:
        text = str(templar.template(trust_as_template(text))).strip()
    return text


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        terms = list(terms or [])
        templar = getattr(self, "_templar", None)
        vars_ = variables or getattr(templar, "available_variables", {}) or {}
        ula = _variable(templar, vars_, _ULA)
        try:
            if terms == ["blocks"]:
                return [ula_blocks(ula) if ula else {}]
            if terms == ["swarm_gwbridge"]:
                return [swarm_gwbridge_ipv6_network(ula) if ula else ""]
            if len(terms) in (2, 3) and terms[0] == "role":
                index = terms[1]
                prefixlen = terms[2] if len(terms) == 3 else None
                return [
                    {
                        "ipv4": role_ipv4_network(
                            _variable(templar, vars_, _POOL), index, prefixlen
                        ),
                        "ipv6": role_ipv6_network(ula, index) if ula else "",
                    }
                ]
        except (TypeError, ValueError) as exc:
            raise AnsibleError(f"address_plan: {exc}") from exc
        raise AnsibleError(f"address_plan: expected {_USAGE}, got {terms!r}")
