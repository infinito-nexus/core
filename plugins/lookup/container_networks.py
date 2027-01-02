"""Lookup ``container_networks``: emit the per-service ``networks:`` attachment
block. Reads the service_registry, the rendering role's ``application_id`` and
``DEPLOYMENT_MODE`` from variables.

Usage in any service template:

    {{ lookup('container_networks') | indent(4) }}
    {{ lookup('container_networks', service_name) | indent(4) }}

Pass the service key for a service that answers to extra names on the role's
default network; they are read from ``services.<service>.network_aliases`` of
the rendering role. Pass ``provider_self_alias=False`` for a sidecar service
that must not carry the provider's own alias, and ``own_network_only=True`` for
one that must not inherit the networks its provider joins as a consumer; add
``reverse_proxy=True`` when a vhost forwards to it, so it keeps the reverse
proxy's network. Pass ``internal='<name>'`` for a service whose only network is
the role-private network ``<name>`` without a route out (``compose_networks``
defines it), and add ``egress=True`` for the one member that also joins
``default``. Pass ``serves=['<name>', ...]`` for a service its internal
networks' members must reach: it joins them next to its role networks. Pass
``reach=['<host>', ...]`` with ``egress=True`` for the hosts the egress forwards
to: it also joins each role network named like one of them.
Pass ``ipv4_address`` to pin the service to a fixed address on the role's own
network in compose mode; swarm ignores the pin. A service of a role that is
not ``verified`` and joins a dual-stack network also gets the ``sysctls:``
block and the ``driver_opts`` that keep its IPv6 off. Pass ``ipv6=False`` for a
service whose peers trust only its pinned IPv4: it gets both on any dual-stack
network, also in a ``verified`` role.
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.networks.lookup_context import build_context, context_subnet6, resolve_var
from utils.networks.render import render_container_networks
from utils.roles.entity.name import entity_name


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        if terms and len(terms) > 1:
            raise AnsibleError(
                "container_networks lookup takes at most one term, the service key"
            )

        ctx = build_context(self, variables)

        application_id = resolve_var(ctx.templar, ctx.vars.get("application_id"))
        if not application_id:
            raise AnsibleError(
                "container_networks lookup: application_id is required in variables"
            )

        serves = kwargs.get("serves") or ()
        reach = kwargs.get("reach") or ()
        for name, value in (("serves", serves), ("reach", reach)):
            if isinstance(value, str):
                raise AnsibleError(
                    f"container_networks lookup: {name} must be a list, "
                    f"not the string {value!r}"
                )
        serves = tuple(serves)

        aliases = None
        if terms:
            path = f"services.{terms[0]}.network_aliases"
            aliases = ctx.lookup_config(str(application_id), path, None)
            if not isinstance(aliases, list) or not all(
                isinstance(alias, str) and alias for alias in aliases
            ):
                raise AnsibleError(
                    f"container_networks lookup: {application_id} {path} "
                    "must be a list of non-empty strings"
                )

        return [
            render_container_networks(
                application_id=str(application_id),
                deployment_mode=ctx.deployment_mode,
                registry=ctx.registry,
                entity_name=entity_name,
                lookup_config=ctx.lookup_config,
                lookup_database=ctx.lookup_database,
                provider_self_alias=bool(kwargs.get("provider_self_alias", True)),
                node_local=bool(kwargs.get("node_local", False)),
                own_network_only=bool(kwargs.get("own_network_only", False)),
                reverse_proxy=bool(kwargs.get("reverse_proxy", False)),
                internal=kwargs.get("internal"),
                egress=bool(kwargs.get("egress", False)),
                serves=serves,
                aliases=aliases,
                reach=tuple(reach),
                ipv4_address=str(kwargs.get("ipv4_address") or ""),
                subnet6_of=lambda role, mode: context_subnet6(ctx, role, mode),
                ipv6=bool(kwargs.get("ipv6", True)),
            )
        ]
