"""External-role naming SPOT.

An external role is one the pull places as ``roles/<name>`` with a
marker: an entry of :data:`MANIFEST_FILE` or an inventory group whose
``applications.<group>`` block marks it with ``custom: true`` and names
the repository it comes from under ``source``. An inventory that runs its
own copy of a :data:`MANIFEST_FILE` role names that repository under
``applications.<role>.fork`` instead. The pull lists every placed path in
``.git/info/exclude``; the deprecated ``web-app-cst-`` prefix is also kept
out of commits by ``.gitignore``.

Keep this module free of imports beyond the standard library: the
project-tree scan helpers in :mod:`utils.cache` read it.
"""

from __future__ import annotations

import json
import os
import re
import stat
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

TIERS: tuple[str, ...] = ("core", "official", "community", "private")
CORE, OFFICIAL, COMMUNITY, PRIVATE = TIERS
COMMUNITY_TOPIC: str = "infinito-nexus-role"
REPOSITORY_PREFIX: str = "i8-role-"
PREFIX: str = "web-app-cst-"
ROLES_GLOB: str = f"roles/{PREFIX}*"
CUSTOM_KEY: str = "custom"
SOURCE_KEY: str = "source"
FORK_KEY: str = "fork"
MANIFEST_FILE: str = "meta/official_roles.yml"
MANIFEST_COMMIT_KEY: str = "commit"
RELEASE_TAG: re.Pattern[str] = re.compile(r"v?\d+\.\d+\.\d+", re.ASCII)
MARKER_FILE: str = ".infinito-custom-role"
MARKER_HEADER: str = "# infinito-nexus custom role"
VERSION_MANIFESTS: tuple[str, ...] = ("Cargo.toml", "pyproject.toml", "package.json")

_MARKER_LIMIT = 4096
_SEMVER = re.compile(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?", re.ASCII)
_ROLE_VERSION_LOOKUP = re.compile(
    r"\{\{\s*lookup\(\s*(['\"])role_version\1\s*,\s*(['\"])(?P<role>[^'\"]+)\2\s*\)\s*\}\}"
)


class CustomRoleError(Exception):
    """A custom-role declaration, fetch or placement that stops the run."""


def is_custom(name: str) -> bool:
    """Whether *name* carries the reserved custom-role prefix.

    Args:
        name: a role directory, inventory group or application_id.
    """
    return name.startswith(PREFIX)


def deprecation_warning(name: str) -> str:
    """Args:
        name: a role carrying :data:`PREFIX`.

    Returns:
        The warning a pull prints once for *name*.
    """
    return (
        f"[WARN] {name}: the {PREFIX} prefix is deprecated; rename the role to a "
        f"normal category name (e.g. web-app-{name[len(PREFIX) :]}) in its own "
        "i8-role-<entity> repository and list it in "
        f"{MANIFEST_FILE}"
    )


def is_external(role: Path) -> bool:
    """Args:
        role: a role directory under ``roles/``.

    Returns:
        Whether a pull placed *role*: it carries a readable marker and is
        no link.
    """
    return not role.is_symlink() and bool(marker_fields(role))


def is_pulled(roles_dir: Path, name: str) -> bool:
    """Args:
        roles_dir: the ``roles/`` directory of a core checkout.
        name: a role directory name.

    Returns:
        Whether ``roles_dir/<name>`` is a role a pull places, never an
        in-tree one.
    """
    return is_custom(name) or is_external(roles_dir / name)


def tier_of(role_dir: Path, registry_names: Collection[str]) -> str:
    """Args:
        role_dir: a role directory under ``roles/``.
        registry_names: the roles :data:`MANIFEST_FILE` lists.

    Returns:
        The tier core derives for *role_dir*: ``official`` for a registry
        role, ``core`` for an in-tree role without a pull marker.

    Raises:
        ValueError: *role_dir* carries a marker but no registry entry, so
            it is a community or private role core files never name.
    """
    if role_dir.name in registry_names:
        return OFFICIAL
    if is_external(role_dir):
        raise ValueError(
            f"{role_dir.name}: a pulled role outside the registry is {COMMUNITY} "
            f"or {PRIVATE}; core derives only {CORE} and {OFFICIAL}"
        )
    return CORE


def is_custom_path(rel_path: str) -> bool:
    """Whether a repository-relative POSIX path lies in a placed custom role.

    Args:
        rel_path: path relative to the repository root, ``/``-separated.
    """
    parts = rel_path.split("/")
    return len(parts) > 1 and parts[0] == "roles" and is_custom(parts[1])


def marker_fields(role: Path) -> dict[str, str]:
    """Return the fields of a role's pull marker, read without following a link.

    Args:
        role: a role directory under ``roles/``.

    Returns:
        ``directory``, ``group``, ``source`` and, when the pull found one,
        ``version`` and ``commit``; a fork also carries ``replaces``, the
        registry pin it stands in for. Empty when the role carries no
        readable marker.
    """
    try:
        descriptor = os.open(
            role / MARKER_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        )
    except OSError:
        return {}
    with os.fdopen(descriptor, encoding="utf-8", errors="replace") as handle:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return {}
        lines = handle.read(_MARKER_LIMIT).splitlines()
    if not lines or lines[0] != MARKER_HEADER:
        return {}
    return dict(line.split(": ", 1) for line in lines[1:] if ": " in line)


def placed_marker(playbook_dir: str | None, application_id: str) -> dict[str, str]:
    """
    Args:
        playbook_dir: the core checkout whose ``roles/`` holds the role.
        application_id: a role the pull placed under ``roles/``.

    Returns:
        The pull marker fields of the placed role.

    Raises:
        CustomRoleError: *application_id* is no role directory name,
            *playbook_dir* is unset, or the pull did not place
            ``roles/<application_id>``.
    """
    if (
        not application_id
        or "/" in application_id
        or "\0" in application_id
        or application_id in (".", "..")
    ):
        raise CustomRoleError(
            f"{application_id!r} is no role directory name; only a role the pull places records its source"
        )
    if not playbook_dir:
        raise CustomRoleError("'playbook_dir' is unavailable.")
    role = Path(playbook_dir) / "roles" / application_id
    fields = {} if role.is_symlink() else marker_fields(role)
    if fields.get("directory") != application_id:
        raise CustomRoleError(f"roles/{application_id} was not placed by a pull")
    return fields


def resolve_role_version(value: str, roles_dir: Path) -> str:
    """Replace each ``{{ lookup('role_version', '<id>') }}`` with the version the pull recorded.

    Args:
        value: a ``meta/services.yml`` field, e.g.
            ``v{{ lookup('role_version', 'web-app-cst-store') }}``.
        roles_dir: the ``roles/`` directory holding the pulled role.

    Returns:
        *value* with every lookup whose role marker carries a version replaced
        by it; a lookup without one stays as written.
    """
    return _ROLE_VERSION_LOOKUP.sub(
        lambda match: (
            marker_fields(roles_dir / match["role"]).get("version") or match[0]
        ),
        value,
    )


def manifest_version(read: Callable[[str], str | None]) -> str:
    """Return the semver the first version manifest of a repository declares.

    Args:
        read: returns the text of a file at the repository root by name, or
            None when the repository has no such file.

    Returns:
        ``[package].version`` of ``Cargo.toml`` (or its
        ``[workspace.package].version``), ``[project].version`` of
        ``pyproject.toml`` or ``version`` of ``package.json``, tried in
        that order; a value that is no semver is passed over. Empty when
        none declares one.
    """
    for name in VERSION_MANIFESTS:
        text = read(name)
        if text is None:
            continue
        version = _declared_version(name, text)
        if _SEMVER.fullmatch(version):
            return version
    return ""


def _declared_version(name: str, text: str) -> str:
    try:
        data = json.loads(text) if name == "package.json" else tomllib.loads(text)
    except (ValueError, RecursionError):
        return ""
    if not isinstance(data, dict):
        return ""
    if name == "package.json":
        candidates = [data]
    elif name == "Cargo.toml":
        workspace = data.get("workspace")
        candidates = [
            data.get("package"),
            workspace.get("package") if isinstance(workspace, dict) else None,
        ]
    else:
        candidates = [data.get("project")]
    for table in candidates:
        value = table.get("version") if isinstance(table, dict) else None
        if isinstance(value, str):
            return value
    return ""
