"""Lookup ``deploy_entities``: the entities whose stacks this deploy brings up.

    {{ lookup('deploy_entities', group_names) }}

Args:
    group_names: every group of the host, after the swarm auto-placement.

Returns:
    The sorted entity names of every role of
    :func:`utils.roles.invocations.deploy_closure`, seeded with the groups of
    the host that ``lookup('deployment').running`` names: the applications of
    ``--id``, or every group of the host without it.
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils import PROJECT_ROOT
from utils.roles.entity.name import entity_name
from utils.roles.invocations import deploy_closure
from utils.roles.validation.invokable import types_from_group_names


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[list[str]]:
        if not terms or len(terms) != 1:
            raise AnsibleError(
                "lookup('deploy_entities', group_names) expects exactly 1 term"
            )
        groups = [str(group) for group in terms[0]]
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        templar = getattr(self, "_templar", None)

        def _lookup(name: str) -> Any:
            return lookup_loader.get(name, loader=self._loader, templar=templar).run(
                [], variables=vars_
            )[0]

        running = {str(app) for app in _lookup("deployment")["running"]}
        try:
            roles = deploy_closure(
                _lookup("applications"),
                [group for group in groups if group in running],
                project_root=PROJECT_ROOT,
                host_types=types_from_group_names(groups),
                group_names=groups,
            )
        except (TypeError, ValueError) as exc:
            raise AnsibleError(f"deploy_entities: {exc}") from exc
        return [sorted({entity_name(role) for role in roles})]
