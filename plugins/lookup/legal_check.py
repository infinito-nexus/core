from __future__ import annotations

from pathlib import Path
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.legal.check import spec_facts
from utils.legal.facts import collect
from utils.legal.vocabulary import load_vocabulary


class LookupModule(LookupBase):
    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        """
        Args:
            terms: the application id whose Playwright run checks its site.
            variables: the play variables; ``group_names`` and ``playbook_dir``
                are read.
            **kwargs: ``legal``, the page addresses, ``service_provider.legal``;
                ``consent_cookie``, ``{name, domains}`` of the visitor's answer
                to the consent popup.

        Returns:
            The facts ``utils.legal.check.spec_facts`` returns for the role.
        """
        if len(terms) != 1 or not {"legal", "consent_cookie"} <= kwargs.keys():
            raise AnsibleError(
                "lookup('legal_check', <application_id>, legal=<service_provider.legal>, "
                "consent_cookie=<name and domains>) expects one application id"
            )
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=self._templar
        ).run([], variables=variables)[0]
        domains = lookup_loader.get(
            "domains", loader=self._loader, templar=self._templar
        ).run([], variables=variables)[0]
        legal = kwargs["legal"] if isinstance(kwargs["legal"], dict) else {}
        root = Path(str(variables["playbook_dir"]))
        facts = collect(applications, list(variables["group_names"]), domains)
        return [
            {
                **spec_facts(facts, str(terms[0]), legal, load_vocabulary(root)),
                "consent_cookie": kwargs["consent_cookie"],
            }
        ]
