from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

from utils.roles.applications.mcp import derive_allowed_consumers

UI_AUDIT_CONSUMER = "web-app-openwebui"
STUB_ROLE = "svc-ai-freellmapi"
GATEWAY_ROLE = "svc-ai-litellm"

Flag = Callable[[str, str], bool]


def stub_served(group_names: Iterable[str], flag: Flag) -> bool:
    """
    Args:
        group_names: the roles this round deploys.
        flag: ``(application_id, config_path) -> bool`` of the resolved config.

    Returns:
        Whether the gateway routes to the FreeLLMAPI mock, which answers a
        request carrying tools with one call to its first tool.
    """
    deployed = set(group_names)
    return (
        STUB_ROLE in deployed
        and GATEWAY_ROLE in deployed
        and flag(STUB_ROLE, "services.mock.enabled")
        and flag(GATEWAY_ROLE, "services.freellmapi.enabled")
        and flag(GATEWAY_ROLE, "services.freellmapi.shared")
    )


def ui_ready(group_names: Iterable[str], flag: Flag) -> bool:
    """
    Args:
        group_names: the roles this round deploys.
        flag: ``(application_id, config_path) -> bool`` of the resolved config.

    Returns:
        Whether the UI runs its MCP specs and reaches the gateway.
    """
    return (
        UI_AUDIT_CONSUMER in set(group_names)
        and flag(UI_AUDIT_CONSUMER, "mcp.enabled")
        and flag(UI_AUDIT_CONSUMER, "services.sso.enabled")
        and flag(UI_AUDIT_CONSUMER, "services.litellm.enabled")
    )


def ui_audit_target(
    group_names: Iterable[str],
    providers: Iterable[str],
    services_by_role: Mapping[str, object],
    flag: Flag,
) -> dict[str, str]:
    """
    Args:
        group_names: the roles this round deploys.
        providers: every adapter-fronted provider's ``application_id``.
        services_by_role: every role's ``services`` mapping, keyed by role id.
        flag: ``(application_id, config_path) -> bool`` of the resolved config.

    Returns:
        ``consumer`` and ``provider``: the first deployed adapter provider, by
        name, with MCP on that admits the UI, or ``""`` for both when the UI's
        tool-call spec does not run this round.
    """
    deployed = list(group_names)
    targets = (
        sorted(
            provider
            for provider in providers
            if provider in deployed
            and flag(provider, "mcp.enabled")
            and UI_AUDIT_CONSUMER
            in derive_allowed_consumers(provider, dict(services_by_role))
        )
        if ui_ready(deployed, flag) and stub_served(deployed, flag)
        else []
    )
    if not targets:
        return {"consumer": "", "provider": ""}
    return {"consumer": UI_AUDIT_CONSUMER, "provider": targets[0]}
