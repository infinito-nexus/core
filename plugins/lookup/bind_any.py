"""Lookup ``bind_any``: the wildcard address a role's services bind inside their container.

Usage:

    listen_address: "{{ lookup('bind_any', application_id) }}"
    address = "{{ lookup('bind_any', application_id, container_port) }}"

Returns ``::`` while the role's network is dual-stack and ``0.0.0.0``
otherwise, so ``legacy`` renders unchanged and a kernel booted with
``ipv6.disable=1`` keeps working. With a port it returns ``[::]:<port>`` or
``0.0.0.0:<port>``.
"""

from __future__ import annotations

from ipaddress import IPv4Address, IPv6Address
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.networks.lookup_context import build_context, context_subnet6

BIND_ANY_IPV4 = str(IPv4Address(0))
BIND_ANY_DUAL_STACK = str(IPv6Address(0))
PORTS = range(1, 65536)
USAGE = "lookup('bind_any', <application id>[, <port>])"


def _port(term: Any) -> int:
    text = str(term).strip()
    if not text.isdigit() or int(text) not in PORTS:
        raise AnsibleError(f"{USAGE}: {term!r} is not a TCP or UDP port")
    return int(text)


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        if not terms or len(terms) > 2 or not str(terms[0]).strip():
            raise AnsibleError(
                f"{USAGE} expects an application id and an optional port"
            )
        application_id = str(terms[0]).strip()
        port = _port(terms[1]) if len(terms) == 2 else None
        ctx = build_context(self, variables)
        try:
            subnet6 = context_subnet6(ctx, application_id, ctx.deployment_mode)
        except AnsibleError as exc:
            raise AnsibleError(f"bind_any: {exc}") from exc
        address = BIND_ANY_DUAL_STACK if subnet6 else BIND_ANY_IPV4
        if port is None:
            return [address]
        host = f"[{address}]" if subnet6 else address
        return [f"{host}:{port}"]
