"""Lookup ``network_ownership``: the docker networks of a host that do not
belong to their entity.

    {{ lookup('network_ownership', probe, group_names).errors }}

Args:
    probe: the registered result of ``container network inspect <every id>``.
    group_names: every group of the host, after the swarm auto-placement.

Returns:
    For every role the deploy may run on the host
    (:func:`utils.roles.invocations.deploy_closure`) that declares
    ``networks.local.subnet``, next to the IPv6 /64 its network renders
    (:func:`utils.networks.lookup_context.context_subnet6`): ``errors``, the
    messages of :func:`utils.preflight.networks.ownership_errors`, and
    ``relocatable``, the networks of
    :func:`utils.preflight.networks.relocatable_networks`.
"""

from __future__ import annotations

import json
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils import PROJECT_ROOT
from utils.networks.lookup_context import build_context, context_subnet6
from utils.preflight.networks import ownership_errors, relocatable_networks
from utils.roles.entity.name import entity_name
from utils.roles.invocations import deploy_closure
from utils.roles.validation.invokable import types_from_group_names

_SUBNET_PATH = "networks.local.subnet"


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[dict[str, list[str]]]:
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
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=ctx.templar
        ).run([], variables=ctx.vars)[0]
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
        return [
            {
                "errors": ownership_errors(networks, declared),
                "relocatable": relocatable_networks(networks, declared),
            }
        ]
