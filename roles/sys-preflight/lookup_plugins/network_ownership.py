"""Lookup ``network_ownership``: the docker networks of a host that do not
belong to their entity, and the own networks the pre-flight recreates.

    {{ lookup('network_ownership', probe, group_names) }}

Args:
    probe: the registered result of ``container network inspect <every id>``.
    group_names: every group of the host, after the swarm auto-placement.

Returns:
    ``{"errors": [...], "recreatable": [{"name": ..., "owners": [...]}],
    "stacks": [{"stack": ..., "name": ..., "id": ...}]}``
    over every role the deploy may run on the host
    (:func:`utils.roles.invocations.deploy_closure`) that declares
    ``networks.local.subnet``: ``recreatable`` lists those of
    :func:`utils.preflight.networks.recreatable_networks` and ``stacks``
    those of :func:`utils.preflight.networks.removable_stacks` whose every
    declaring role this deploy runs, which a whitelist narrows to its
    ``application_closure``, and ``errors`` holds the messages of
    :func:`utils.preflight.networks.ownership_errors` for every other network.
"""

from __future__ import annotations

import json
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils import PROJECT_ROOT
from utils.preflight.networks import (
    ownership_errors,
    recreatable_networks,
    removable_stacks,
)
from utils.roles.entity.name import entity_name
from utils.roles.invocations import deploy_closure
from utils.roles.validation.invokable import types_from_group_names

_SUBNET_PATH = "networks.local.subnet"
_FORMER_PROJECT_PATH = "networks.local.former_project"


def _inspected(probe: Any) -> list[dict[str, Any]]:
    """Args:
        probe: the registered result of the network inspect command.

    Returns:
        The networks it printed.

    Raises:
        AnsibleError: when it holds no JSON.
    """
    try:
        return json.loads(probe["stdout"])
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise AnsibleError(
            f"network_ownership: unparsable network inspect probe: {exc}"
        ) from exc


class LookupModule(LookupBase):
    def _lookup(
        self, name: str, terms: list[Any], variables: dict[str, Any], **kwargs: Any
    ) -> Any:
        plugin = lookup_loader.get(
            name, loader=self._loader, templar=getattr(self, "_templar", None)
        )
        return plugin.run(terms, variables=variables, **kwargs)[0]

    def _declared(
        self, roles: set[str], variables: dict[str, Any]
    ) -> dict[str, list[tuple[str, str]]]:
        """Args:
            roles: every role the deploy may run on the host.
            variables: the variables of the host.

        Returns:
            Per network name, each role that declares it with its subnet.
        """
        declared: dict[str, list[tuple[str, str]]] = {}
        for role in sorted(roles):
            subnet = self._lookup("config", [role, _SUBNET_PATH, ""], variables)
            if subnet and str(subnet).strip():
                declared.setdefault(entity_name(role), []).append(
                    (role, str(subnet).strip())
                )
        return declared

    def _former(
        self, roles: set[str], variables: dict[str, Any]
    ) -> dict[str, list[str]]:
        """Args:
            roles: every role the deploy may run on the host.
            variables: the variables of the host.

        Returns:
            Per network name, the compose projects older releases started
            the stack of its roles under.
        """
        former: dict[str, list[str]] = {}
        for role in sorted(roles):
            project = self._lookup(
                "config", [role, _FORMER_PROJECT_PATH, ""], variables
            )
            if project:
                former.setdefault(entity_name(role), []).append(str(project))
        return former

    def _rebuilt(self, roles: set[str], variables: dict[str, Any]) -> set[str]:
        """Args:
            roles: every role the deploy may run on the host.
            variables: the variables of the host.

        Returns:
            The roles among them that this deploy runs.
        """
        whitelist = self._lookup("deployment", [], variables)["whitelist"]
        if not whitelist:
            return set(roles)
        return roles & set(self._lookup("application_closure", [whitelist], variables))

    def _runs(
        self,
        roles: set[str],
        declared: dict[str, list[tuple[str, str]]],
        variables: dict[str, Any],
    ) -> set[str]:
        """Args:
            roles: every role the deploy may run on the host.
            declared: per network name, each role that declares it.
            variables: the variables of the host.

        Returns:
            The networks whose every declaring role this deploy runs.
        """
        rebuilt = self._rebuilt(roles, variables)
        return {
            name
            for name, claims in declared.items()
            if rebuilt.issuperset(role for role, _ in claims)
        }

    def _roles(self, groups: list[str], variables: dict[str, Any]) -> set[str]:
        """Args:
            groups: every group of the host.
            variables: the variables of the host.

        Returns:
            Every role the deploy may run on the host.

        Raises:
            AnsibleError: when the closure of the deploy cannot be resolved.
        """
        try:
            return deploy_closure(
                self._lookup(
                    "applications",
                    [],
                    variables,
                    every_role="the closure follows the services of every role",
                ),
                groups,
                project_root=PROJECT_ROOT,
                host_types=types_from_group_names(groups),
                group_names=groups,
            )
        except (TypeError, ValueError) as exc:
            raise AnsibleError(f"network_ownership: {exc}") from exc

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
        networks = _inspected(probe)
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        roles = self._roles([str(group) for group in group_names], vars_)
        declared = self._declared(roles, vars_)
        runs = self._runs(roles, declared, vars_)
        drifted = recreatable_networks(networks, declared, self._former(roles, vars_))
        stacks = [
            network
            for network in removable_stacks(networks, declared)
            if network["stack"] in runs
        ]
        recreatable = [
            {"name": name, "owners": drifted[name]}
            for name in sorted(runs & drifted.keys())
        ]
        gone = {network["name"] for network in recreatable + stacks}
        kept = [
            network for network in networks if str(network.get("Name", "")) not in gone
        ]
        return [
            {
                "errors": ownership_errors(kept, declared),
                "recreatable": recreatable,
                "stacks": stacks,
            }
        ]
