from __future__ import annotations

from pathlib import Path
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.legal.facts import declarations
from utils.legal.gateway import load_sources, named
from utils.legal.providers import named_by_hand


class LookupModule(LookupBase):
    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        """
        Args:
            terms: none.
            variables: the play variables; ``group_names`` and ``playbook_dir``
                are read.
            **kwargs: ``instance``, the merged ``service_provider``, and
                ``gateway``, as in ``utils.legal.gateway.Sources``.

        Returns:
            Every inventory key the recipients of a deployed role still need:
            its own, or the one of the gateway role its models come through.
        """
        if terms or not {"instance", "gateway"} <= kwargs.keys():
            raise AnsibleError(
                "lookup('legal_undeclared', instance=..., gateway=...) takes no terms"
            )
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=self._templar
        ).run(
            [],
            variables=variables,
            every_role="the check covers what every role declares",
        )[0]
        instance = kwargs["instance"] if isinstance(kwargs["instance"], dict) else {}
        roles = declarations(
            applications, list(variables["group_names"]), named_by_hand(instance)
        )
        try:
            sources = load_sources(
                Path(str(variables["playbook_dir"])), instance, kwargs["gateway"]
            )
            return [named(roles, applications, sources)[1]]
        except ValueError as error:
            raise AnsibleError(f"legal providers: {error}") from error
