from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

OVERRIDABLE_PROVIDER_PREFIX = "svc-ctl-"

PER_APP_SERVICE_KEYS = frozenset(
    {
        "alm_compose",
        "cln_apps",
        "hlth_container",
        "hlth_csp",
        "hlth_webserver",
        "mtn_rbac_sync",
        "rpr_container_soft",
    }
)


def _services(applications: Mapping[str, Any], app_id: str) -> Mapping[str, Any]:
    app = applications.get(app_id)
    services = app.get("services") if isinstance(app, Mapping) else None
    return services if isinstance(services, Mapping) else {}


def declares_service(
    applications: Mapping[str, Any],
    app_id: str,
    service_keys: Iterable[str],
) -> bool:
    """Args:
        applications: the play's application configs.
        app_id: the application to inspect.
        service_keys: the equivalent keys of one service.

    Returns:
        Whether app_id sets ``enabled`` on any of service_keys itself.
    """
    services = _services(applications, app_id)
    return any(
        isinstance(services.get(key), Mapping) and "enabled" in services[key]
        for key in service_keys
    )


def service_opt_outs(
    applications: Mapping[str, Any],
    service_key: str,
    app_ids: Iterable[str] | None = None,
) -> list[str]:
    """Args:
        applications: the play's application configs.
        service_key: a key of PER_APP_SERVICE_KEYS.
        app_ids: the applications to judge; every application when omitted.

    Returns:
        The sorted applications that declare service_key themselves without
        both ``enabled`` and ``shared``. The provider role drops them from its
        lists of domains, containers, manifests and units.

    Raises:
        ValueError: service_key is host-only and cannot be switched off per
            application.
    """
    if service_key not in PER_APP_SERVICE_KEYS:
        raise ValueError(
            f"service_opt_outs: '{service_key}' is host-only; only "
            f"{sorted(PER_APP_SERVICE_KEYS)} can be switched off per application"
        )
    candidates = applications if app_ids is None else app_ids
    opted_out = []
    for app_id in candidates:
        if not declares_service(applications, app_id, [service_key]):
            continue
        entry = _services(applications, app_id)[service_key]
        if not (bool(entry.get("enabled")) and bool(entry.get("shared"))):
            opted_out.append(app_id)
    return sorted(opted_out)
