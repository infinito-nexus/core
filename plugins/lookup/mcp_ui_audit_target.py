"""Lookup ``mcp_ui_audit_target``: the provider the UI's tool-call spec calls.

"{{ lookup('mcp_ui_audit_target') }}"
-> {"consumer": "web-app-openwebui", "provider": "svc-db-qdrant"}
-> {"consumer": "", "provider": ""} when the spec does not run this round
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.roles.applications.mcp_bearer import adapter_providers
from utils.roles.applications.mcp_ui_audit import ui_audit_target


def truthy(value: object) -> bool:
    """
    Args:
        value: a resolved config value, a bool or its rendered string.

    Returns:
        Whether the value reads as ``true``.
    """
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "yes", "1"}


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        if terms:
            raise AnsibleError(
                "mcp_ui_audit_target: expected no terms, lookup('mcp_ui_audit_target')"
            )
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        templar = getattr(self, "_templar", None)
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=templar
        ).run(
            [], variables=vars_, every_role="every role may be a consumer of the target"
        )[0]
        config = lookup_loader.get("config", loader=self._loader, templar=templar)

        def flag(application_id: str, path: str) -> bool:
            return truthy(config.run([application_id, path, False], variables=vars_)[0])

        services_by_role = {
            role_id: entry.get("services")
            for role_id, entry in applications.items()
            if isinstance(entry, dict)
        }
        return [
            ui_audit_target(
                list(vars_.get("group_names") or []),
                sorted(adapter_providers()),
                services_by_role,
                flag,
            )
        ]
