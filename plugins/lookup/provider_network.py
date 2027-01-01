"""Lookup ``provider_network``: the name of the network the provider of a service
shares, from the service registry.

Usage in ``vars/main.yml``, for a container that starts outside the compose file
or a service that pins an address:

    {{ lookup('provider_network', 'redis') }}

It names the network and joins nothing. Whether the role joins it follows from
``meta/networks.yml`` of the provider.

Args:
    terms: the service key, such as ``redis``.

Returns:
    The entity name of the provider, on kubernetes its namespace.
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.modes import KUBERNETES
from utils.networks.lookup_context import build_context
from utils.roles.entity.name import entity_name


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        if not terms or len(terms) != 1:
            raise AnsibleError(
                "provider_network lookup takes one term, the service key"
            )

        ctx = build_context(self, variables)
        key = str(terms[0])
        if key not in ctx.registry:
            raise AnsibleError(
                f"provider_network: no role provides {key!r} as a shared service"
            )
        provider = ctx.registry[key]["role"]
        return [
            provider if ctx.deployment_mode == KUBERNETES else entity_name(provider)
        ]
