from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.roles.applications.mcp import MCP_SOURCE_CREDENTIALS
from utils.roles.applications.mcp_bearer import adapter_environment


def _application_id(terms: list[Any] | None) -> str:
    cleaned = [str(term).strip() for term in terms or []]
    if len(cleaned) != 1 or not cleaned[0]:
        raise AnsibleError(
            "mcp_adapter_env: expected the provider's application_id, "
            "e.g. lookup('mcp_adapter_env', 'web-app-gitea')"
        )
    return cleaned[0]


def _environment(application_id: str, mcp: dict[str, Any]) -> dict[str, str]:
    source = (mcp.get("credential") or {}).get("source")
    if source != MCP_SOURCE_CREDENTIALS:
        raise AnsibleError(
            f"mcp_adapter_env: {application_id} reads its MCP credential from "
            f"{source!r}; an adapter sidecar reads only {MCP_SOURCE_CREDENTIALS!r}"
        )
    environment = adapter_environment(mcp)
    empty = sorted(name for name, key in environment.items() if not key)
    if empty:
        raise AnsibleError(
            f"mcp_adapter_env: {application_id} names no credential key for "
            f"{empty}, so the sidecar would start without that secret"
        )
    return environment


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        """
        Args:
            terms: exactly one provider application_id.
            variables: the play variables the config lookup resolves against.

        Returns:
            One dict NAME -> secret for the provider's adapter.env:
            ADAPTER_BEARER from secrets.credentials.<mcp.credential.key> plus
            every mcp.adapter.environment entry.
        """
        application_id = _application_id(terms)
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        config = lookup_loader.get(
            "config", loader=self._loader, templar=getattr(self, "_templar", None)
        )
        mcp = config.run([application_id, "mcp"], variables=vars_)[0]
        return [
            {
                name: config.run(
                    [application_id, f"secrets.credentials.{key}"], variables=vars_
                )[0]
                for name, key in _environment(application_id, mcp).items()
            }
        ]
