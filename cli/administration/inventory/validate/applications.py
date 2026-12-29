"""Application-block validation: host_vars keys vs role contract."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cli.administration.roles.marker import placed_roles
from utils.cache.applications import get_application_defaults, get_variants
from utils.manager.credential_key import OVERRIDE_SECTION, SECRETS_KEY
from utils.roles.custom import CUSTOM_KEY, FORK_KEY, SOURCE_KEY, is_custom
from utils.roles.entity.name import entity_name
from utils.roles.mode_switches import MODE_SWITCHES

from .keys import recursive_keys
from .open_subtrees import open_subtree_paths

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

POSTGRES_PROVIDER = "svc-db-postgres"
OWN_POSTGRES_KEYS = {
    "services.postgres.image",
    "services.postgres.version",
    "services.postgres.upgrade",
    "services.postgres.upgrade.move_major",
}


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
            ``custom``/``source``/``fork`` keys are legal, as are those of a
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
    return external and key.split(".", 1)[0] in (CUSTOM_KEY, SOURCE_KEY, FORK_KEY)


def _mode_switch_keys(app_id: str) -> set[str]:
    entity = entity_name(app_id)
    keys: set[str] = set()
    for switch in MODE_SWITCHES:
        path = f"services.{entity}.{switch}"
        keys |= {"services", f"services.{entity}", path, f"{path}.enabled"}
    return keys


def _own_postgres_keys(declared: set[str], contract: RoleContract) -> set[str]:
    """Args:
        declared: the keys the role and its variants declare.
        contract: the keys the roles allow.

    Returns:
        What a role with a PostgreSQL service may override of the central
        database's defaults without a default of its own.
    """
    if "services.postgres" not in declared:
        return set()
    provider = recursive_keys(contract.defaults.get(POSTGRES_PROVIDER, {}))
    return provider & OWN_POSTGRES_KEYS


def _legal_keys(app_id: str, contract: RoleContract) -> set[str]:
    legal = recursive_keys(contract.defaults[app_id]) | _mode_switch_keys(app_id)
    for variant in contract.variants.get(app_id, []):
        legal |= recursive_keys(variant)
    return legal | _own_postgres_keys(legal, contract)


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
        errs.extend(
            f"{source}: Missing default for {app_id}: {key}"
            for key in recursive_keys(conf)
            if not (
                key == SECRETS_KEY
                or key.startswith(OVERRIDE_SECTION)
                or _declares_custom_role(app_id, key, contract.pulled)
                or key in legal_keys
                or key.startswith(opened)
            )
        )
    return errs
