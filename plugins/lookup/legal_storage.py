from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.legal.consent import STATISTICS, statistics_storage
from utils.legal.facts import declarations


class LookupModule(LookupBase):
    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        """
        Args:
            terms: ``statistics``, the only selection.
            variables: the play variables; ``group_names`` is read.

        Returns:
            What ``utils.legal.consent.statistics_storage`` returns for the
            deployed roles.
        """
        if list(terms) != [STATISTICS]:
            raise AnsibleError(
                f"lookup('legal_storage', '{STATISTICS}') expects that one term"
            )
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=self._templar
        ).run(
            [], variables=variables, every_role="the page lists what every role stores"
        )[0]
        roles = declarations(applications, list(variables["group_names"]), listed=())
        return [statistics_storage(roles)]
