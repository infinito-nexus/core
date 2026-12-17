"""Check that every role opts in to or out of Wazuh the one way."""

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
from utils.roles.applications.services.wazuh.log_files import HOST_LOG_FILES_KEY
from utils.roles.entity.name import entity_name

if TYPE_CHECKING:
    from pathlib import Path

OPT_IN_GATE = "{{ 'web-app-wazuh' in group_names }}"
OPT_IN_KEYS = frozenset(
    {"bond", "enabled", "shared", "rule_block", CANARY_KEY, HOST_LOG_FILES_KEY}
)
PROBE_KEYS = frozenset({"secret", "path", "data", "headers", "referer"})


def opt_in_shape_errors(applications: dict[str, Any], roles_dir: Path) -> list[str]:
    """Check that every role opts into Wazuh, declares a canary and ships probes the one way.

    Args:
        applications: role id to merged application defaults, unrendered.
        roles_dir: the directory holding ``<role>/files/wazuh``.

    Returns:
        One message per role whose ``services.wazuh`` is neither an opt-out
        (``enabled: false`` with a ``reason``) nor the opt-in
        ``{bond: 1, enabled: <gate>, shared: <gate>, rule_block: <int>, canary: <bool>}`` (or ``enabled: true, shared: false`` for a provider most apps depend on)
        with the gate ``{{ 'web-app-wazuh' in group_names }}``; that declares
        a canary without ``services.<entity>.ports.local.http``; or that ships
        ``files/wazuh/secret_probes.yml`` without a rule block or with a probe
        lacking ``secret`` and ``path``.
    """
    errors: list[str] = []
    for role in sorted(applications):
        entity = entity_name(role)
        if entity == PROVIDER_ENTITY:
            continue
        config = _wazuh_config(applications[role])
        probes = load_secret_probes(wazuh_dir(roles_dir, role) / PROBES_FILE)
        if config is None:
            if probes:
                errors.append(
                    f"{role}: ships {PROBES_FILE} but does not opt in with a rule block"
                )
            continue
        if config.get("enabled") is False:
            if probes:
                errors.append(f"{role}: ships {PROBES_FILE} but opts out of Wazuh")
            continue
        unknown = sorted(set(config) - OPT_IN_KEYS)
        if unknown:
            errors.append(f"{role}: services.wazuh carries unknown keys {unknown}")
        if (config.get("enabled"), config.get("shared")) not in (
            (OPT_IN_GATE, OPT_IN_GATE),
            (True, False),
        ):
            errors.append(
                f'{role}: services.wazuh must set enabled and shared both to "{OPT_IN_GATE}", '
                "or enabled true and shared false for a provider most apps depend on, so it "
                "never pulls the Wazuh stack into their deploys"
            )
        if config.get("bond") != 1:
            errors.append(f"{role}: services.wazuh.bond must be 1")
        if not isinstance(config.get("rule_block"), int) or isinstance(
            config.get("rule_block"), bool
        ):
            errors.append(
                f"{role}: an opt-in needs an integer services.wazuh.rule_block"
            )
        host_files = config.get(HOST_LOG_FILES_KEY, [])
        if not isinstance(host_files, list) or not all(
            isinstance(path, str) and (path.startswith("/") or path.startswith("{{"))
            for path in host_files
        ):
            errors.append(
                f"{role}: services.wazuh.{HOST_LOG_FILES_KEY} must list absolute host paths"
            )
        canary = config.get(CANARY_KEY, False)
        if not isinstance(canary, bool):
            errors.append(f"{role}: services.wazuh.{CANARY_KEY} must be true or false")
        elif canary:
            services = applications[role].get("services") or {}
            port = (
                ((services.get(entity) or {}).get("ports") or {}).get("local") or {}
            ).get("http")
            if port is None:
                errors.append(
                    f"{role}: declares the HTTP canary but services.{entity}.ports.local.http is not set"
                )
        errors.extend(
            f"{role}: every secret probe needs secret and path, got {probe}"
            for probe in probes
            if not isinstance(probe, dict)
            or "secret" not in probe
            or "path" not in probe
            or set(probe) - PROBE_KEYS
        )
    return errors


def opt_out_errors(applications: dict[str, Any]) -> list[str]:
    """Check that every role that switches Wazuh off says why.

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
