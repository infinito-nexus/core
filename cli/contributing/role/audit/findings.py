from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from cli.administration.roles.declaration import entity_collisions
from cli.administration.roles.manifest import read_manifest
from cli.contributing.role.repository.render import (
    LICENSE_FILE,
    ROLES_DIR,
    repository_name,
)
from cli.contributing.role.verify.hashes import (
    RENDER,
    caller_drift,
    pinned_template,
    read_pin,
)
from utils.roles.categories import role_name_error
from utils.roles.custom import MANIFEST_FILE, PREFIX, REPOSITORY_PREFIX, is_custom
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_MAIN, ROLE_FILE_TASKS_MAIN
from utils.roles.validation.mapping import role_violations

if TYPE_CHECKING:
    from cli.administration.roles.declaration import Source

KINDS: tuple[str, ...] = (
    "placement",
    "prefix",
    "pin",
    "caller",
    "license",
    "mapping",
    "name",
    "topic",
)
PLACEMENT, PREFIXED, PIN, CALLER, LICENCE, MAPPING, NAME, TOPIC = KINDS
ROLE_FILES: tuple[str, ...] = (ROLE_FILE_META_MAIN, ROLE_FILE_TASKS_MAIN)
CREATE = "i8-role-create --from"
MAPPING_SPOT = "utils/roles/mapping.py"


@dataclass(frozen=True)
class Finding:
    """
    Args:
        kind: one of :data:`KINDS`.
        message: the problem, naming its path, and the fix.
    """

    kind: str
    message: str

    def line(self) -> str:
        return f"[{self.kind}] {self.message}"


@dataclass(frozen=True)
class CoreTree:
    """
    Args:
        roles_dir: core's ``roles/``, whose in-tree roles hold their names.
        registry: core's ``meta/official_roles.yml``.
        root: the core git checkout the caller template is read from at the
            commit a repository pins.
    """

    roles_dir: Path
    registry: Path
    root: Path


def role_dirs(root: Path) -> list[Path]:
    """
    Args:
        root: the repository to walk; hidden directories are skipped.

    Returns:
        Every directory inside a ``roles/`` directory that carries a
        ``meta/main.yml`` or ``tasks/main.yml``, in path order; the walk does
        not descend into a role.
    """
    found: list[Path] = []
    for current, dirs, _files in os.walk(root):
        here = Path(current)
        dirs[:] = sorted(name for name in dirs if not name.startswith("."))
        if here.parent.name == ROLES_DIR and any(
            (here / name).is_file() for name in ROLE_FILES
        ):
            found.append(here)
            dirs[:] = []
    return found


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _misplaced(root: Path, role: Path) -> list[Finding]:
    if root.name.startswith(REPOSITORY_PREFIX) and role.parent == root / ROLES_DIR:
        return []
    return [
        Finding(
            PLACEMENT,
            f"{_relative(root, role)}: role {role.name} lies outside the "
            f"{ROLES_DIR}/ of an {REPOSITORY_PREFIX}* repository; move it with "
            f"`{CREATE} {role}`",
        )
    ]


def _prefixed(root: Path, role: Path) -> list[Finding]:
    if not is_custom(role.name):
        return []
    return [
        Finding(
            PREFIXED,
            f"{_relative(root, role)}: the {PREFIX} prefix is deprecated; rename "
            f"the role to web-app-{role.name.removeprefix(PREFIX)} with "
            f"`{CREATE} {role}`",
        )
    ]


def _mapping(root: Path, role: Path) -> list[Finding]:
    return [
        Finding(
            MAPPING,
            f"{_relative(root, role)}/{location}: {kind}; follow the role type "
            f"of {MAPPING_SPOT}",
        )
        for kind, location in role_violations(role)
    ]


def _repository_of(url: str) -> str:
    return PurePosixPath(urlsplit(url).path).name.removesuffix(".git")


def _official(core: CoreTree) -> dict[str, Source]:
    registry, _ = read_manifest(core.registry, core.roles_dir)
    return {**registry.pinned, **registry.unbundled}


def _names(
    root: Path, role: Path, core: CoreTree, sources: dict[str, Source]
) -> list[Finding]:
    name = role.name
    errors = [error] if (error := role_name_error(name)) else []
    errors.extend(entity_collisions(dict.fromkeys([name]), core.roles_dir))
    entity = entity_name(name)
    errors.extend(
        f"{name}: {MANIFEST_FILE} lists {listed} from {source.url}, which holds "
        f"the entity name '{entity}'; rename the role and its application_id"
        for listed, source in sorted(sources.items())
        if entity_name(listed) == entity
        and not (listed == name and _repository_of(source.url) == root.name)
    )
    return [Finding(NAME, error) for error in errors]


def _layout(root: Path, roles: list[Path]) -> tuple[Path | None, list[Finding]]:
    placed = [role for role in roles if role.parent == root / ROLES_DIR]
    if not placed:
        return None, [
            Finding(
                PLACEMENT,
                f"{ROLES_DIR}/: holds no role; an {REPOSITORY_PREFIX}* repository "
                f"holds exactly one, render it with `{RENDER}`",
            )
        ]
    findings = [
        Finding(
            PLACEMENT,
            f"{_relative(root, extra)}: a second role; an {REPOSITORY_PREFIX}* "
            f"repository holds one, move it with `{CREATE} {extra}`",
        )
        for extra in placed[1:]
    ]
    role = placed[0]
    expected = repository_name(role.name)
    if root.name != expected:
        findings.append(
            Finding(
                PLACEMENT,
                f".: the repository {root.name} holds {role.name}, whose "
                f"repository is {expected}; rename the repository",
            )
        )
    return role, findings


def _licence(root: Path) -> list[Finding]:
    path = root / LICENSE_FILE
    if path.is_file() and path.stat().st_size:
        return []
    return [
        Finding(
            LICENCE,
            f"{LICENSE_FILE}: missing or empty; add the SPDX licence text the "
            f"role's galaxy_info.license names, e.g. with `{RENDER}`",
        )
    ]


def _pinned(root: Path, role: Path | None, tree: CoreTree) -> list[Finding]:
    pin, errors = read_pin(root)
    if pin is None or role is None:
        return [Finding(PIN, error) for error in errors]
    template, missing = pinned_template(tree.root, pin)
    findings = [Finding(PIN, error) for error in missing]
    if template is not None:
        findings.extend(
            Finding(CALLER, error)
            for error in caller_drift(root, role.name, pin, template)
        )
    return findings


def audit(root: Path, core: CoreTree) -> list[Finding]:
    """
    Args:
        root: the repository to audit.
        core: the core checkout whose names and registry the roles meet.

    Returns:
        Every finding, role by role in path order, then the repository-level
        ones of an ``i8-role-*`` repository: layout, licence, ``infinito.yml``
        and the caller hashes.
    """
    root = root.resolve()
    roles = role_dirs(root)
    sources = _official(core)
    findings: list[Finding] = []
    for role in roles:
        findings.extend(_misplaced(root, role))
        findings.extend(_prefixed(root, role))
        findings.extend(_mapping(root, role))
        findings.extend(_names(root, role, core, sources))
    if not root.name.startswith(REPOSITORY_PREFIX):
        return findings
    role, layout = _layout(root, roles)
    findings.extend(layout)
    findings.extend(_licence(root))
    findings.extend(_pinned(root, role, core))
    return findings
