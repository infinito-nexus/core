from __future__ import annotations

import posixpath
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from utils.roles.meta_lookup import (
    MetaServicesShapeError,
    PathLike,
    _primary_entry,
    _read_meta_services,
    _resolve_role,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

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


def required_devices(roles_dir: Path, role_ids: Sequence[str]) -> dict[str, list[str]]:
    """Args:
        roles_dir: the repository's ``roles`` directory.
        role_ids: the roles a deploy round runs.

    Returns:
        Every device the roles name in ``requires_devices``, mapped to the roles
        that need it, both in the order the round names them.
    """
    needs: dict[str, list[str]] = {}
    for role in role_ids:
        for device in get_role_requires_devices(roles_dir / role, role_name=role):
            needs.setdefault(device, []).append(role)
    return needs


def main(argv: list[str]) -> int:
    """Args:
        argv: the roles directory, then the role ids of a deploy.

    Returns:
        0 after printing every device path the roles require in
        ``requires_devices``, one per line; 2 when no role id is given or one
        names no role below the roles directory.
    """
    if len(argv) < 2:
        print("usage: devices <roles_dir> <role_id>...", file=sys.stderr)
        return 2
    roles_dir = Path(argv[0]).resolve()
    unknown = [role for role in argv[1:] if not (roles_dir / role).is_dir()]
    if unknown:
        print(f"no role below {roles_dir}: {', '.join(unknown)}", file=sys.stderr)
        return 2
    for device in required_devices(roles_dir, argv[1:]):
        print(device)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
