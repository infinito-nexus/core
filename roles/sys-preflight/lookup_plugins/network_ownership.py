"""Lookup ``network_ownership``: the docker networks of a host that do not
belong to their entity, and the networks the pre-flight recreates or a
migration moves.

    {{ lookup('network_ownership', probe, group_names).errors }}

Args:
    probe: the registered result of ``container network inspect <every id>``.
    group_names: every group of the host, after the swarm auto-placement.

Returns:
    ``{"errors": [...], "recreatable": [{"name": ..., "owners": [...]}],
    "relocatable": {name: [subnet, ...]}, "borrowed": {name: [subnet, ...]}}``
    over every role the deploy may run on the host
    (:func:`utils.roles.invocations.deploy_closure`) that declares
    ``networks.local.subnet``, next to the IPv6 /64 its network renders
    (:func:`utils.networks.lookup_context.context_subnet6`): ``recreatable``
    lists those of :func:`utils.preflight.networks.recreatable_networks` whose
    every declaring role this deploy runs, which a whitelist narrows to its
    ``application_closure``, ``errors`` holds the messages of
    :func:`utils.preflight.networks.ownership_errors` for every other network,
    and ``relocatable`` holds the networks of
    :func:`utils.preflight.networks.relocatable_networks` with the subnets
    they move to. ``borrowed`` holds the same over the roles the host does not
    deploy: a consumer creates the network of such a role to join it.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils import PROJECT_ROOT
from utils.networks.lookup_context import build_context, context_subnet6
from utils.preflight.networks import (
    ownership_errors,
    recreatable_networks,
    relocatable_networks,
)
from utils.roles.entity.name import entity_name
from utils.roles.invocations import deploy_closure
from utils.roles.validation.invokable import types_from_group_names

if TYPE_CHECKING:
    from utils.networks.lookup_context import NetworkLookupContext

_SUBNET_PATH = "networks.local.subnet"
_FORMER_PROJECT_PATH = "networks.local.former_project"


class LookupModule(LookupBase):
    def _lookup(self, name: str, terms: list[Any], ctx: NetworkLookupContext) -> Any:
        plugin = lookup_loader.get(name, loader=self._loader, templar=ctx.templar)
        return plugin.run(terms, variables=ctx.vars)[0]

    def _declared(
        self, roles: set[str], ctx: NetworkLookupContext
    ) -> dict[str, list[tuple[str, str, str]]]:
        """Args:
            roles: every role the deploy may run on the host.
            ctx: the network context of the host.

        Returns:
            Per network name, each role that declares it with its IPv4 subnet
            and its IPv6 /64, which is empty while the network is IPv4 only.
        """
        declared: dict[str, list[tuple[str, str, str]]] = {}
        for role in sorted(roles):
            subnet = str(ctx.lookup_config(role, _SUBNET_PATH, "") or "").strip()
            if not subnet:
                continue
            try:
                subnet6 = context_subnet6(ctx, role, ctx.deployment_mode)
            except AnsibleError as exc:
                raise AnsibleError(f"network_ownership: {exc}") from exc
            declared.setdefault(entity_name(role), []).append((role, subnet, subnet6))
        return declared

    def _former(
        self, roles: set[str], ctx: NetworkLookupContext
    ) -> dict[str, list[str]]:
        """Args:
            roles: every role the deploy may run on the host.
            ctx: the network context of the host.

        Returns:
            Per network name, the compose projects older releases started
            the stack of its roles under.
        """
        former: dict[str, list[str]] = {}
        for role in sorted(roles):
            project = ctx.lookup_config(role, _FORMER_PROJECT_PATH, "")
            if project:
                former.setdefault(entity_name(role), []).append(str(project))
        return former

    def _rebuilt(self, roles: set[str], ctx: NetworkLookupContext) -> set[str]:
        """Args:
            roles: every role the deploy may run on the host.
            ctx: the network context of the host.

        Returns:
            The roles among them that this deploy runs.
        """
        whitelist = self._lookup("deployment", [], ctx)["whitelist"]
        if not whitelist:
            return set(roles)
        return roles & set(self._lookup("application_closure", [whitelist], ctx))

    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        if not terms or len(terms) != 2:
            raise AnsibleError(
                "lookup('network_ownership', probe, group_names) expects exactly 2 terms"
            )
        probe, group_names = terms
        try:
            networks = json.loads(probe["stdout"])
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise AnsibleError(
                f"network_ownership: unparsable network inspect probe: {exc}"
            ) from exc

        groups = [str(group) for group in group_names]
        ctx = build_context(self, variables)
        applications = self._lookup("applications", [], ctx)
        try:
            roles = deploy_closure(
                applications,
                groups,
                project_root=PROJECT_ROOT,
                host_types=types_from_group_names(groups),
                group_names=groups,
            )
        except (TypeError, ValueError) as exc:
            raise AnsibleError(f"network_ownership: {exc}") from exc

        declared = self._declared(roles, ctx)
        former = self._former(roles, ctx)
        rebuilt = self._rebuilt(roles, ctx)
        foreign = {str(network.get("Name", "")) for network in networks} - set(declared)
        borrowed = self._declared(
            {role for role in applications if entity_name(role) in foreign}, ctx
        )
        recreatable = {
            name: owners
            for name, owners in recreatable_networks(networks, declared, former).items()
            if rebuilt.issuperset(role for role, *_ in declared[name])
        }
        kept = [
            network
            for network in networks
            if str(network.get("Name", "")) not in recreatable
        ]
        return [
            {
                "errors": ownership_errors(kept, declared),
                "recreatable": [
                    {"name": name, "owners": owners}
                    for name, owners in sorted(recreatable.items())
                ],
                "relocatable": relocatable_networks(networks, declared),
                "borrowed": relocatable_networks(networks, borrowed),
            }
        ]
