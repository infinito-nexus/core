from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from plugins.lookup.mcp_servers import deploy_closure
from utils.cache.applications import get_merged_applications

KEYCLOAK = "web-app-keycloak"
ADAPTER = "adapter"
MCP_PATHS = (("mcp",),)


def deployed_roles(
    groups: Mapping[str, Iterable[str]], closure: Iterable[str]
) -> set[str]:
    """
    Args:
        groups: the inventory groups, each to its hosts.
        closure: the roles an ephemeral run deploys (``deploy_closure`` of
            ``mcp_servers``, the set its server discovery narrows to); empty
            narrows nothing.

    Returns:
        Every group that holds at least one host, narrowed to ``closure``.
    """
    held = {name for name, hosts in groups.items() if list(hosts or [])}
    narrowed = set(closure)
    return held & narrowed if narrowed else held


def mcp_oidc_providers(
    applications: Mapping[str, Any],
    groups: Mapping[str, Iterable[str]],
    closure: Iterable[str],
) -> list[str]:
    """
    Args:
        applications: application id -> a mapping holding at least its ``mcp`` block.
        groups: the inventory groups, each to its hosts.
        closure: the roles an ephemeral run deploys; empty narrows nothing.

    Returns:
        Every deployed adapter provider while Keycloak is deployed, except one
        that opted out with ``mcp.adapter.oidc: false``, sorted; nothing
        without Keycloak.

    Raises:
        ValueError: an ``mcp.adapter.oidc`` that is no literal boolean or sits
            on a role that is no adapter provider, or any provider, deployed
            or not, that demands ``true`` while Keycloak is not deployed.
    """
    deployed = deployed_roles(groups, closure)

    def mcp_of(app_id: str) -> Mapping[str, Any]:
        block = (applications.get(app_id) or {}).get("mcp")
        return block if isinstance(block, Mapping) else {}

    def opt_in(app_id: str) -> Any:
        adapter = mcp_of(app_id).get(ADAPTER)
        return adapter.get("oidc") if isinstance(adapter, Mapping) else None

    invalid = sorted(
        f"{app_id} ({value!r})"
        for app_id in applications
        if (value := opt_in(app_id)) is not None
        and (
            not isinstance(value, bool)
            or mcp_of(app_id).get("implementation") != ADAPTER
        )
    )
    if invalid:
        raise ValueError(
            f"mcp.adapter.oidc must be the literal true or false on an adapter "
            f"provider, but {invalid} set it otherwise; a quoted value or an "
            f"opt-in on a role without an adapter would be ignored"
        )
    providers = sorted(
        app_id for app_id in deployed if mcp_of(app_id).get("implementation") == ADAPTER
    )
    if KEYCLOAK not in deployed:
        demanded = sorted(app_id for app_id in applications if opt_in(app_id) is True)
        if demanded:
            raise ValueError(
                f"{demanded} set mcp.adapter.oidc: true but {KEYCLOAK} is not "
                f"deployed, so no token could ever reach them; deploy {KEYCLOAK} "
                f"or remove the setting"
            )
        return []
    return [app_id for app_id in providers if opt_in(app_id) is not False]


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        if terms:
            raise AnsibleError("mcp_oidc_providers: takes no terms")
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        applications = get_merged_applications(
            variables=vars_, templar=self._templar, paths=MCP_PATHS
        )
        try:
            return [
                mcp_oidc_providers(
                    applications,
                    vars_["groups"],
                    deploy_closure(self._loader, self._templar, vars_),
                )
            ]
        except ValueError as error:
            raise AnsibleError(f"mcp_oidc_providers: {error}") from error
