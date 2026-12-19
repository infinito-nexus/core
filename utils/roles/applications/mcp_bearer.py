from __future__ import annotations

import importlib.util
from collections.abc import Mapping
from functools import cache
from typing import Any

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.mcp import (
    MCP_IMPLEMENTATION_ADAPTER,
    derive_allowed_consumers,
)
from utils.roles.applications.mcp_adapter import MCP_ADAPTER_BEARER_ENV
from utils.roles.e2e_cli import E2E_CLI_ROLE
from utils.roles.mapping import ROLE_FILE_META_MCP

MCP_ADAPTER_AUTH = PROJECT_ROOT / "roles/svc-ai-mcp-adapter/files/python/auth.py"


def adapter_providers() -> dict[str, Mapping[str, Any]]:
    """
    Returns:
        Each adapter-fronted role's name mapped to its ``meta/mcp.yml`` block.
    """
    providers: dict[str, Mapping[str, Any]] = {}
    for path in sorted((PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_MCP}")):
        mcp = load_yaml_any(str(path), default_if_missing={})
        if (
            isinstance(mcp, Mapping)
            and mcp.get("implementation") == MCP_IMPLEMENTATION_ADAPTER
        ):
            providers[path.parent.parent.name] = mcp
    return providers


def adapter_environment(mcp: Mapping[str, Any]) -> dict[str, str]:
    """
    Args:
        mcp: an adapter-fronted role's ``meta/mcp.yml`` block.

    Returns:
        Each secret environment name of the sidecar mapped to the key of the
        role's ``secrets.credentials`` it is read from: ``ADAPTER_BEARER`` from
        ``credential.key``, the rest from ``adapter.environment``.
    """
    credential = mcp.get("credential")
    adapter = mcp.get("adapter")
    environment = adapter.get("environment") if isinstance(adapter, Mapping) else None
    return {
        MCP_ADAPTER_BEARER_ENV: str(
            (credential if isinstance(credential, Mapping) else {}).get("key") or ""
        ).strip(),
        **(dict(environment) if isinstance(environment, Mapping) else {}),
    }


@cache
def adapter_auth() -> Any:
    """
    Returns:
        The ``auth`` module the adapter image ships, loaded from its file.
    """
    spec = importlib.util.spec_from_file_location("mcp_adapter_auth", MCP_ADAPTER_AUTH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def client_bearer(token: str, implementation: object, consumer: str) -> str:
    """
    Args:
        token: the provider credential ``resolve_credential`` returned.
        implementation: the provider's ``mcp.implementation``.
        consumer: the client's ``application_id``.

    Returns:
        The bearer derived for ``consumer`` when an adapter fronts the
        provider, else ``token`` unchanged; empty while no token resolved.
    """
    if implementation != MCP_IMPLEMENTATION_ADAPTER or not token:
        return token
    return adapter_auth().consumer_bearer(token, consumer)


def adapter_clients(
    provider_id: str, services_by_role: dict[str, object], probe_runs: bool
) -> list[str]:
    """
    Args:
        provider_id: the adapter-fronted provider's ``application_id``.
        services_by_role: every role's ``services`` mapping, keyed by role id.
        probe_runs: ``lookup('e2e_cli').runs`` of this play.

    Returns:
        The clients ``mcp_servers`` admits for the provider, plus the CLI test
        role while the play runs it.
    """
    probe = {E2E_CLI_ROLE} if probe_runs else set()
    return sorted({*derive_allowed_consumers(provider_id, services_by_role), *probe})
