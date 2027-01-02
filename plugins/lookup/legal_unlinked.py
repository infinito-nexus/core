from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.legal.native import unlinked_sites


class LookupModule(LookupBase):
    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        """
        Args:
            terms: none.
            variables: the play variables; ``group_names`` is read.

        Returns:
            ``<role> (<domain>)`` for every deployed site that shows the legal
            links neither through the platform bar nor through a native entry.
        """
        if terms:
            raise AnsibleError("lookup('legal_unlinked') takes no terms")
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=self._templar
        ).run(
            [],
            variables=variables,
            every_role="the check covers what every role declares",
        )[0]
        domains = lookup_loader.get(
            "domains", loader=self._loader, templar=self._templar
        ).run([], variables=variables)[0]
        return [unlinked_sites(applications, list(variables["group_names"]), domains)]
