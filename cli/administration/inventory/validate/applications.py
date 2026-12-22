"""Application-block validation: host_vars keys vs role contract."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cli.administration.roles.marker import placed_roles
from utils.access.classes import CLASS_NAME
from utils.access.routes import ROUTES_KEY, override_keys
from utils.cache.applications import get_application_defaults, get_variants
from utils.manager.credential_key import OVERRIDE_SECTION, SECRETS_KEY
from utils.roles.custom import CUSTOM_KEY, SOURCE_KEY, is_custom
from utils.roles.entity.name import entity_name
from utils.roles.mode_switches import MODE_SWITCHES

from .keys import recursive_keys
from .open_subtrees import open_subtree_paths

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping


@dataclass(frozen=True)
class RoleContract:
    """
    Args:
        defaults: application id mapped to its role's defaults.
        variants: application id mapped to its meta/variants.yml overlays,
            whose keys are legal too.
        open_paths: application id mapped to the paths its meta/services.yml
            opens with ``# nocheck: inventory-open-subtree``; any key below
            one of them is legal.
        pulled: the roles a pull placed under ``roles/``; their
            ``custom``/``source`` keys are legal, as are those of a
            ``web-app-cst-*`` application.
    """

    defaults: Mapping[str, Any]
    variants: Mapping[str, list]
    open_paths: Mapping[str, Collection[str]]
    pulled: Collection[str]


def read_contract(roles_dir: str) -> RoleContract:
    """Args:
        roles_dir: the ``roles/`` directory the inventory is checked against.

    Returns:
        The contract every role under *roles_dir* declares.
    """
    return RoleContract(
        defaults=get_application_defaults(roles_dir=roles_dir),
        variants=get_variants(roles_dir=roles_dir),
        open_paths=open_subtree_paths(roles_dir),
        pulled={role.name for role in placed_roles(Path(roles_dir))},
    )


def _declares_custom_role(app_id: str, key: str, pulled: Collection[str]) -> bool:
    external = is_custom(app_id) or app_id in pulled
    return external and key.split(".", 1)[0] in (CUSTOM_KEY, SOURCE_KEY)


def _value_at(conf, key: str):
    node = conf
    for part in key.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def _route_errors(app_id: str, conf, defaults, source: str) -> list[str]:
    """
    Args:
        app_id: the application id.
        conf: the inventory block of the application.
        defaults: the role defaults of the application.
        source: the file the block came from, for the messages.
    """
    legal = override_keys(defaults.get(ROUTES_KEY))
    errs: list[str] = []
    for key in sorted(recursive_keys({ROUTES_KEY: conf.get(ROUTES_KEY)})):
        value = _value_at(conf, key)
        if key not in legal:
            errs.append(f"{source}: Missing default for {app_id}: {key}")
        elif not isinstance(value, dict) and not CLASS_NAME.match(str(value)):
            errs.append(
                f"{source}: {app_id}: {key} must name an access class, not {value!r}"
            )
    return errs


def _mode_switch_keys(app_id: str) -> set[str]:
    entity = entity_name(app_id)
    keys: set[str] = set()
    for switch in MODE_SWITCHES:
        path = f"services.{entity}.{switch}"
        keys |= {"services", f"services.{entity}", path, f"{path}.enabled"}
    return keys


def _legal_keys(app_id: str, contract: RoleContract) -> set[str]:
    legal = recursive_keys(contract.defaults[app_id]) | _mode_switch_keys(app_id)
    for variant in contract.variants.get(app_id, []):
        legal |= recursive_keys(variant)
    return legal


def compare_application_keys(
    applications: Mapping[str, Any], source: str, contract: RoleContract
) -> list[str]:
    """Args:
        applications: application id mapped to its block in one inventory file.
        source: the inventory file every error line names.
        contract: the keys the roles allow.

    Returns:
        One line per unknown application and per key that no default,
        overlay, mode switch, custom-role declaration or open path allows.
    """
    errs: list[str] = []
    for app_id, conf in applications.items():
        if app_id not in contract.defaults:
            errs.append(f"{source}: Unknown application '{app_id}'")
            continue
        legal_keys = _legal_keys(app_id, contract)
        opened = tuple(f"{path}." for path in contract.open_paths.get(app_id, ()))
        if isinstance(conf, dict) and ROUTES_KEY in conf:
            errs.extend(
                _route_errors(app_id, conf, contract.defaults[app_id], source)
            )
        errs.extend(
            f"{source}: Missing default for {app_id}: {key}"
            for key in recursive_keys(conf)
            if not (
                key == SECRETS_KEY
                or key.startswith(OVERRIDE_SECTION)
                or key.split(".", 1)[0] == ROUTES_KEY
                or _declares_custom_role(app_id, key, contract.pulled)
                or key in legal_keys
                or key.startswith(opened)
            )
        )
    return errs
