"""Lookup ``mcp_adapter_clients``: the consumers an adapter sidecar admits.

"{{ lookup('mcp_adapter_clients', 'web-app-gitea') }}"
-> ["test-e2e-cli", "web-app-hermes", "web-app-openwebui"]
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.roles.applications.mcp_bearer import adapter_clients


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        terms = [str(term).strip() for term in terms or []]
        if len(terms) != 1 or not terms[0]:
            raise AnsibleError(
                "mcp_adapter_clients: expected the provider's application_id, "
                "e.g. lookup('mcp_adapter_clients', 'web-app-gitea')"
            )
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        templar = getattr(self, "_templar", None)
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=templar
        ).run(
            [], variables=vars_, every_role="every role may be a client of the adapter"
        )[0]
        services_by_role = {
            role_id: config.get("services")
            for role_id, config in applications.items()
            if isinstance(config, dict)
        }
        probe = lookup_loader.get("e2e_cli", loader=self._loader, templar=templar).run(
            [], variables=vars_
        )[0]
        return [adapter_clients(terms[0], services_by_role, bool(probe["runs"]))]
