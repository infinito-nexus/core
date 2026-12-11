from __future__ import annotations

import functools
from pathlib import Path

from utils.roles.meta_lookup import (
    MetaServicesShapeError,
    PathLike,
    _primary_entry,
    _read_meta_services,
    _resolve_role,
)

from . import PROJECT_ROOT


def get_role_ha(role: PathLike, *, role_name: str | None = None) -> dict:
    """Return the role's primary-entity ``ha`` block, or ``{}`` when absent.

    Args:
        role: role name (relative to ``roles/``) or absolute role directory.
        role_name: canonical role name when ``role`` is an arbitrary path.
    """
    role_dir, name = _resolve_role(role, role_name)
    primary = _primary_entry(name, _read_meta_services(role_dir))
    if primary is None:
        return {}
    raw = primary.get("ha")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise MetaServicesShapeError(
            f"Invalid ha type in meta/services.yml for role '{name}': "
            f"expected mapping, got {type(raw).__name__}."
        )
    return raw


def get_role_service_keys(
    role: PathLike, *, role_name: str | None = None
) -> frozenset[str]:
    """Return the top-level entity keys of the role's ``meta/services.yml``.

    Args:
        role: role name (relative to ``roles/``) or absolute role directory.
        role_name: canonical role name when ``role`` is an arbitrary path.
    """
    role_dir, _name = _resolve_role(role, role_name)
    return frozenset(_read_meta_services(role_dir) or {})


@functools.cache
def _roles_with_ha(base_key: str) -> tuple[str, ...]:
    matches: list[str] = []
    for role_dir in sorted(Path(base_key).iterdir()):
        if not role_dir.is_dir():
            continue
        try:
            block = get_role_ha(role_dir, role_name=role_dir.name)
        except MetaServicesShapeError:
            continue
        if block.get("capable") is True:
            matches.append(role_dir.name)
    return tuple(matches)


def iter_roles_with_ha(*, roles_dir: PathLike | None = None) -> list[str]:
    """Returns: the sorted names of the roles whose primary entity declares ``ha.capable: true``."""
    base = Path(roles_dir) if roles_dir is not None else PROJECT_ROOT / "roles"
    if not base.is_dir():
        return []
    return list(_roles_with_ha(str(base.resolve())))
