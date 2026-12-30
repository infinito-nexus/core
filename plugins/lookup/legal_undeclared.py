from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.legal.facts import declarations
from utils.legal.providers import undeclared


class LookupModule(LookupBase):
    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        """
        Args:
            terms: none.
            variables: the play variables; ``group_names`` is read.
            **kwargs: ``instance``, the merged ``service_provider``.

        Returns:
            The inventory key of every deployed role that leaves its
            recipients to the instance while the inventory declares none.
        """
        if terms or "instance" not in kwargs:
            raise AnsibleError(
                "lookup('legal_undeclared', instance=...) takes no terms"
            )
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=self._templar
        ).run(
            [],
            variables=variables,
            every_role="the check covers what every role declares",
        )[0]
        roles = declarations(applications, list(variables["group_names"]))
        instance = kwargs["instance"] if isinstance(kwargs["instance"], dict) else {}
        return [undeclared(roles, instance)]
