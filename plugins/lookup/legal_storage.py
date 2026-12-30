from __future__ import annotations

from pathlib import Path
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.legal.consent import consent_storage
from utils.legal.facts import declarations
from utils.legal.vocabulary import load_vocabulary


class LookupModule(LookupBase):
    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        """
        Args:
            terms: ``consent``, the only selection.
            variables: the play variables; ``group_names`` and ``playbook_dir``
                are read.

        Returns:
            The cookie names and patterns of the deployed roles whose category
            needs consent.
        """
        if list(terms) != ["consent"]:
            raise AnsibleError(
                "lookup('legal_storage', 'consent') expects the term 'consent'"
            )
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=self._templar
        ).run(
            [], variables=variables, every_role="the page lists what every role stores"
        )[0]
        roles = declarations(applications, list(variables["group_names"]))
        root = Path(str(variables["playbook_dir"]))
        return [consent_storage(roles, load_vocabulary(root))]
