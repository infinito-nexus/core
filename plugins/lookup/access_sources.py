from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.access.classes import operator_sources
from utils.access.edge import edge_variables
from utils.access.sources import builtin_sources
from utils.access.variables import rendered
from utils.networks.tor_egress import role_subnets


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        if terms:
            raise AnsibleError("lookup('access_sources') takes no terms")
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        templar = getattr(self, "_templar", None)

        edge = edge_variables(variables, templar)

        def var(name: str) -> Any:
            return rendered(templar, edge.get(name))

        mesh = lookup_loader.get(
            "mesh_ranges", loader=self._loader, templar=templar
        ).run([], variables=edge)[0]
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=templar
        ).run([], variables=edge)[0]
        try:
            builtin = builtin_sources(
                mesh_ranges=mesh,
                private_cidrs=var("NETWORK_PRIVATE_CIDRS"),
                role_subnets=role_subnets(applications, var("group_names") or []),
                docker_address_pools=var("NETWORK_DOCKER_ADDRESS_POOLS"),
                live_subnets=var("ACCESS_DOCKER_LIVE_SUBNETS") or [],
            )
            return [{**builtin, **operator_sources(var("ACCESS_SOURCES"))}]
        except ValueError as exc:
            raise AnsibleError(f"access_sources: {exc}") from exc
