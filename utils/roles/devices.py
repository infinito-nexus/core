from __future__ import annotations

import posixpath
import re

from utils.roles.meta_lookup import (
    MetaServicesShapeError,
    PathLike,
    _primary_entry,
    _read_meta_services,
    _resolve_role,
)

DEVICE_PATH = re.compile(r"/dev/[A-Za-z0-9._+/-]+")


def _is_device_list(raw: object) -> bool:
    """Args:
        raw: the value of ``requires_devices``.

    Returns:
        Whether it is a non-empty list of distinct, normalised paths below ``/dev``.
    """
    if not isinstance(raw, list) or not raw:
        return False
    if not all(isinstance(item, str) for item in raw):
        return False
    return len(set(raw)) == len(raw) and all(
        DEVICE_PATH.fullmatch(item) and posixpath.normpath(item) == item for item in raw
    )


def get_role_requires_devices(
    role: PathLike, *, role_name: str | None = None
) -> list[str]:
    """Args:
        role: role name below ``roles/`` or a role directory.
        role_name: canonical role name when ``role`` is an arbitrary path.

    Returns:
        The host devices ``meta/services.yml.<primary_entity>.requires_devices``
        names, or ``[]`` when the role declares none. A present key that is not a
        non-empty list of distinct paths below ``/dev`` raises
        :class:`MetaServicesShapeError`.
    """
    role_dir, name = _resolve_role(role, role_name)
    primary = _primary_entry(name, _read_meta_services(role_dir))
    if primary is None:
        return []
    raw = primary.get("requires_devices")
    if raw is None:
        return []
    if not _is_device_list(raw):
        raise MetaServicesShapeError(
            f"Invalid requires_devices in meta/services.yml for role '{name}': "
            f"{raw!r} (expected a non-empty list of distinct device paths below "
            f"/dev, such as [/dev/kvm])."
        )
    return list(raw)
