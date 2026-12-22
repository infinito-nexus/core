from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from ansible.errors import AnsibleError
from ansible.module_utils.parsing.convert_bool import boolean
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from plugins.lookup.mcp_oidc_providers import deployed_roles
from plugins.lookup.mcp_servers import deploy_closure
from utils.roles.applications.mcp import MCP_DELEGATED_AUTHS, derive_allowed_consumers
from utils.roles.e2e_cli import E2E_CLI_ROLE


def mcp_adapter_clients(
    provider: str,
    applications: Mapping[str, Any],
    groups: Mapping[str, Iterable[str]],
    closure: Iterable[str],
    oidc: bool,
    probe_runs: bool = False,
) -> list[str]:
    """
    Args:
        provider: the adapter provider's application id.
        applications: application id -> a mapping holding at least its
            ``mcp`` and ``services`` blocks.
        groups: the inventory groups, each to its hosts.
        closure: the roles an ephemeral run deploys; empty narrows nothing.
        oidc: whether the provider's adapter runs in ``oidc`` mode.
        probe_runs: ``lookup('e2e_cli').runs`` of this play.

    Returns:
        The clients the provider admits that get a consumer bearer of their
        own, sorted: every deployed one in ``bearer`` mode, in ``oidc`` mode
        only those whose ``supported_auths`` lack ``oidc``; plus the CLI test
        role while the play runs it in ``bearer`` mode.
    """
    deployed = deployed_roles(groups, closure)
    services_by_role = {
        role: (config or {}).get("services")
        for role, config in applications.items()
        if isinstance(config, Mapping)
    }

    def presents_tokens(role: str) -> bool:
        mcp = (applications.get(role) or {}).get("mcp")
        auths = mcp.get("supported_auths") if isinstance(mcp, Mapping) else None
        return bool(MCP_DELEGATED_AUTHS & set(auths or []))

    admitted = {
        role
        for role in derive_allowed_consumers(provider, services_by_role)
        if role in deployed and not (oidc and presents_tokens(role))
    }
    if probe_runs and not oidc:
        admitted.add(E2E_CLI_ROLE)
    return sorted(admitted)


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        oidc: Any = None,
        **kwargs: Any,
    ) -> list[Any]:
        terms = list(terms or [])
        if len(terms) != 1 or not str(terms[0]).strip():
            raise AnsibleError(
                "mcp_adapter_clients: expected the provider's application_id, "
                "e.g. lookup('mcp_adapter_clients', 'web-app-gitea', oidc=true)"
            )
        try:
            oidc_mode = boolean(oidc, strict=True)
        except TypeError as error:
            raise AnsibleError("mcp_adapter_clients: oidc must be a boolean") from error
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        templar = getattr(self, "_templar", None)
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=templar
        ).run([], variables=vars_)[0]
        probe = lookup_loader.get("e2e_cli", loader=self._loader, templar=templar).run(
            [], variables=vars_
        )[0]
        return [
            mcp_adapter_clients(
                str(terms[0]).strip(),
                applications,
                vars_["groups"],
                deploy_closure(self._loader, templar, vars_),
                oidc_mode,
                bool(probe["runs"]),
            )
        ]
