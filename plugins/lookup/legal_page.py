from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.legal.facts import declarations
from utils.legal.pages.addresses import address
from utils.legal.providers import named_by_hand


class LookupModule(LookupBase):
    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        """
        Args:
            terms: one page name of ``utils.legal.pages.build.PAGES`` or ``report``.
            variables: the play variables; ``group_names`` is read, and
                ``service_provider.legal.statements`` and ``providers`` of the
                inventory when set.
            **kwargs: ``base``, the base URL of web-svc-html.

        Returns:
            The page's address, the empty string while web-svc-legal is not
            deployed or the page has no facts.
        """
        if len(terms) != 1 or "base" not in kwargs:
            raise AnsibleError(
                "lookup('legal_page', <page>, base=<html url>) expects one page"
            )
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        deployed = list(variables["group_names"])
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=self._templar
        ).run(
            [],
            variables=variables,
            every_role="the page lists what every role declares",
        )[0]
        provider = variables.get("service_provider") or {}
        statements = (provider.get("legal") or {}).get("statements") or {}
        try:
            return [
                address(
                    str(terms[0]),
                    str(kwargs["base"]),
                    deployed,
                    declarations(applications, deployed, named_by_hand(provider)),
                    statements,
                )
            ]
        except ValueError as error:
            raise AnsibleError(str(error)) from error
