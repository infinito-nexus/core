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
to: it also joins each role network named like one of them. Pass
``metrics=True`` for the one service that reads the native metrics of other
roles: it also joins their networks.

``engine_overlay=True`` adds the engine-internal overlay, and
``engine_overlay_aliases=[...]`` names the service there alone; ``roles_only`` /
``roles_exclude`` filter the provider overlays by role id;
``include_default=False`` drops ``default``.
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.networks.lookup_context import build_context, resolve_var
from utils.networks.render import render_container_networks
from utils.roles.entity.name import entity_name


def _names(value: Any, what: str) -> list[str]:
    """Args:
        value: the option or config value to check.
        what: how the error message names it.

    Returns:
        value, once it is a list of non-empty strings; AnsibleError otherwise.
    """
    if not isinstance(value, list) or not all(
        isinstance(name, str) and name for name in value
    ):
        raise AnsibleError(
            f"container_networks lookup: {what} must be a list of non-empty strings"
        )
    return value


def _name_list(value: Any, option: str) -> tuple[str, ...]:
    """Args:
        value: the ``serves`` or ``reach`` option, a list of names or None.
        option: the option name the error message names.

    Returns:
        The names as a tuple; AnsibleError for a single string.
    """
    if isinstance(value, str):
        raise AnsibleError(
            f"container_networks lookup: {option} must list names, "
            f"not the string {value!r}"
        )
    return tuple(value or ())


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

        aliases = None
        if terms:
            path = f"services.{terms[0]}.network_aliases"
            aliases = _names(
                ctx.lookup_config(str(application_id), path, None),
                f"{application_id} {path}",
            )
        engine_overlay_aliases = kwargs.get("engine_overlay_aliases")
        if engine_overlay_aliases is not None:
            engine_overlay_aliases = _names(
                engine_overlay_aliases, "engine_overlay_aliases"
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
                serves=_name_list(kwargs.get("serves"), "serves"),
                engine_overlay=bool(kwargs.get("engine_overlay", False)),
                engine_overlay_aliases=engine_overlay_aliases,
                roles_only=kwargs.get("roles_only"),
                roles_exclude=kwargs.get("roles_exclude"),
                include_default=bool(kwargs.get("include_default", True)),
                aliases=aliases,
                reach=_name_list(kwargs.get("reach"), "reach"),
                scraped=ctx.scraped(str(application_id))
                if kwargs.get("metrics")
                else (),
            )
        ]
