from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.roles.applications.services.wazuh import (
    CANARY_KEY,
    OPT_OUT_REASON_KEY,
    PROBES_FILE,
    PROVIDER_ENTITY,
    _wazuh_config,
    load_secret_probes,
    wazuh_dir,
)
from utils.roles.applications.services.wazuh.canary import local_http_port
from utils.roles.applications.services.wazuh.log_files import HOST_LOG_FILES_KEY
from utils.roles.entity.name import entity_name

if TYPE_CHECKING:
    from pathlib import Path

OPT_IN_KEYS = frozenset({"rule_block", CANARY_KEY, HOST_LOG_FILES_KEY})
PROBE_KEYS = frozenset({"secret", "path", "data", "headers", "referer"})


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _host_files_valid(host_files: Any) -> bool:
    return isinstance(host_files, list) and all(
        isinstance(path, str) and path.startswith(("/", "{{")) for path in host_files
    )


def _canary_errors(role: str, config: dict[str, Any], application: Any) -> list[str]:
    if CANARY_KEY not in config:
        return []
    if config[CANARY_KEY] is not False:
        return [
            f"{role}: services.wazuh.{CANARY_KEY} may only be false; the canary "
            f"is derived from services.{entity_name(role)}.ports.local.http"
        ]
    if local_http_port(application, entity_name(role)) is None:
        return [
            f"{role}: services.wazuh.{CANARY_KEY}: false is redundant, the role "
            "publishes no local HTTP port"
        ]
    return []


def _opt_in_errors(role: str, config: dict[str, Any], application: Any) -> list[str]:
    errors: list[str] = []
    derived = sorted(set(config) - OPT_IN_KEYS)
    if derived:
        errors.append(
            f"{role}: services.wazuh sets {derived}; an opt-in sets only "
            f"{sorted(OPT_IN_KEYS)}, the rest is derived"
        )
    if not _is_int(config.get("rule_block")):
        errors.append(f"{role}: an opt-in needs an integer services.wazuh.rule_block")
    if HOST_LOG_FILES_KEY in config and not _host_files_valid(
        config[HOST_LOG_FILES_KEY]
    ):
        errors.append(
            f"{role}: services.wazuh.{HOST_LOG_FILES_KEY} must list absolute host paths"
        )
    return [*errors, *_canary_errors(role, config, application)]


def _probe_errors(role: str, probes: list[Any]) -> list[str]:
    return [
        f"{role}: every secret probe needs secret and path, got {probe}"
        for probe in probes
        if not isinstance(probe, dict)
        or "secret" not in probe
        or "path" not in probe
        or set(probe) - PROBE_KEYS
    ]


def _role_errors(role: str, application: Any, roles_dir: Path) -> list[str]:
    config = _wazuh_config(application)
    probes = load_secret_probes(wazuh_dir(roles_dir, role) / PROBES_FILE)
    if config is None:
        if probes:
            return [
                f"{role}: ships {PROBES_FILE} but does not opt in with a rule block"
            ]
        return []
    if config.get("enabled") is False:
        if probes:
            return [f"{role}: ships {PROBES_FILE} but opts out of Wazuh"]
        return []
    return [*_opt_in_errors(role, config, application), *_probe_errors(role, probes)]


def opt_in_shape_errors(applications: dict[str, Any], roles_dir: Path) -> list[str]:
    """
    Args:
        applications: role id to merged application defaults, unrendered.
        roles_dir: the directory holding ``<role>/files/wazuh``.

    Returns:
        One message per role whose ``services.wazuh`` is neither an opt-out
        (``enabled: false`` with a ``reason``) nor an opt-in that sets only an
        integer ``rule_block``, optionally ``host_log_files`` (absolute host
        paths) and ``canary: false`` (only on a role publishing
        ``services.<entity>.ports.local.http``); or that ships
        ``files/wazuh/secret_probes.yml`` without a rule block or with a probe
        lacking ``secret`` and ``path``. The host agent derives everything
        else: an opt-in is collected and never shared, so it never pulls the
        Wazuh stack into a deploy.
    """
    errors: list[str] = []
    for role in sorted(applications):
        if entity_name(role) != PROVIDER_ENTITY:
            errors.extend(_role_errors(role, applications[role], roles_dir))
    return errors


def opt_out_errors(applications: dict[str, Any]) -> list[str]:
    """
    Args:
        applications: role id to merged application defaults, unrendered.

    Returns:
        One message per role whose ``services.wazuh.enabled`` is a literal
        ``false`` without a non-empty ``services.wazuh.reason``.
    """
    errors = []
    for role in sorted(applications):
        config = _wazuh_config(applications[role])
        if config is None or config.get("enabled") is not False:
            continue
        reason = config.get(OPT_OUT_REASON_KEY)
        if not isinstance(reason, str) or not reason.strip():
            errors.append(
                f"{role}: services.wazuh.enabled is false, so its container logs never reach "
                f"Wazuh; add services.wazuh.{OPT_OUT_REASON_KEY} with the reason"
            )
    return errors
