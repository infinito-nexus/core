"""Lookup ``public_bind_hosts``: the host addresses a role publishes public ports on.

Usage:

    {{ lookup('container_ports', ['stalwart', 'smtp', lookup('public_bind_hosts', application_id)]) }}

Returns ``[DOCKER_PUBLIC_BIND_HOST]``, followed by ``DOCKER_PUBLIC_BIND_HOST_V6``
while that is set and the role's network is dual-stack. With ``userland-proxy``
off, Docker forwards an IPv6 host port only to a container that has an IPv6
address, so a publish on IPv6 for an IPv4-only network would advertise a port
nothing serves.
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.networks.address import is_global_ip
from utils.networks.lookup_context import (
    build_context,
    context_subnet6,
    required_var,
)

_ANY_IPV6 = "::"


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[list[str]]:
        if not terms or len(terms) != 1 or not str(terms[0]).strip():
            raise AnsibleError(
                "lookup('public_bind_hosts', <application id>) expects one application id"
            )
        application_id = str(terms[0]).strip()
        ctx = build_context(self, variables)
        try:
            ipv4 = str(required_var(ctx, "DOCKER_PUBLIC_BIND_HOST")).strip()
            ipv6 = str(required_var(ctx, "DOCKER_PUBLIC_BIND_HOST_V6")).strip()
            subnet6 = context_subnet6(ctx, application_id, ctx.deployment_mode)
        except AnsibleError as exc:
            raise AnsibleError(f"public_bind_hosts: {exc}") from exc
        if not ipv4:
            raise AnsibleError("public_bind_hosts: DOCKER_PUBLIC_BIND_HOST is empty")
        if not ipv6 or not subnet6:
            return [[ipv4]]
        if ipv6 != _ANY_IPV6 and (":" not in ipv6 or not is_global_ip(ipv6)):
            raise AnsibleError(
                f"public_bind_hosts: DOCKER_PUBLIC_BIND_HOST_V6 {ipv6!r} is not a "
                "global IPv6 address; set networks.internet.ip6 to the host's "
                "global address or leave NETWORK_IP_FAMILIES at [ipv4]"
            )
        return [[ipv4, ipv6]]
