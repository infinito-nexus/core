"""Application-block validation: host_vars keys vs role contract."""

from __future__ import annotations

from utils.manager.credential_key import OVERRIDE_SECTION, SECRETS_KEY
from utils.roles.custom import CUSTOM_KEY, SOURCE_KEY, is_custom
from utils.roles.entity.name import entity_name
from utils.roles.mode_switches import MODE_SWITCHES

from .keys import recursive_keys


def _declares_custom_role(app_id: str, key: str) -> bool:
    return is_custom(app_id) and key.split(".", 1)[0] in (CUSTOM_KEY, SOURCE_KEY)


def _mode_switch_keys(app_id: str) -> set[str]:
    entity = entity_name(app_id)
    keys: set[str] = set()
    for switch in MODE_SWITCHES:
        path = f"services.{entity}.{switch}"
        keys |= {"services", f"services.{entity}", path, f"{path}.enabled"}
    return keys


def compare_application_keys(
    applications, application_defaults, source, variants=None, *, open_paths
):
    """Args:
        applications: application id mapped to its block in one inventory file.
        application_defaults: application id mapped to its role's defaults.
        source: the inventory file every error line names.
        variants: application id mapped to its meta/variants.yml overlays,
            whose keys are legal too.
        open_paths: application id mapped to the paths its meta/services.yml
            opens with ``# nocheck: inventory-open-subtree``; any key below
            one of them is legal.

    Returns:
        One line per unknown application and per key that no default,
        overlay, mode switch, custom-role declaration or open path allows.
    """
    variants = variants or {}
    errs: list[str] = []
    for app_id, conf in applications.items():
        if app_id not in application_defaults:
            errs.append(f"{source}: Unknown application '{app_id}'")
            continue
        legal_keys = recursive_keys(application_defaults[app_id])
        legal_keys |= _mode_switch_keys(app_id)
        for variant in variants.get(app_id, []):
            legal_keys |= recursive_keys(variant)
        opened = tuple(f"{path}." for path in open_paths.get(app_id, ()))
        for key in recursive_keys(conf):
            if key == SECRETS_KEY or key.startswith(OVERRIDE_SECTION):
                continue
            if _declares_custom_role(app_id, key):
                continue
            if key not in legal_keys and not key.startswith(opened):
                errs.append(f"{source}: Missing default for {app_id}: {key}")
    return errs
