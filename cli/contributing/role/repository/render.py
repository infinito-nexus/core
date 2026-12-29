from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from cli.contributing.role.repository.manifest import (
    LICENSE_DIR,
    LICENSE_SUFFIX,
    registry_roles,
)
from cli.contributing.role.repository.pin import CORE_SLUG
from cli.contributing.role.skeleton import render as skeleton
from cli.contributing.role.skeleton.render import (
    SUFFIX,
    Placement,
    RenderError,
    environment,
    render_tree,
    write_tree,
)
from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.distros import galaxy_platforms
from utils.meta.scan import iter_role_dirs
from utils.roles.applications.wazuh.monitoring import ROLE_PREFIXES
from utils.roles.custom import COMMUNITY_TOPIC as TOPIC
from utils.roles.custom import MANIFEST_FILE, REPOSITORY_PREFIX
from utils.roles.entity.name import entity_name
from utils.roles.mapping import (
    ROLE_FILE_META_USERS,
    ROLE_TYPE_APPLICATION,
    ROLE_TYPE_USER,
)

if TYPE_CHECKING:
    from cli.contributing.role.repository.manifest import Manifest

TEMPLATE_PATH = PurePosixPath("templates", "roles", "repository")
TEMPLATE_DIR = PROJECT_ROOT / TEMPLATE_PATH
TYPES_DIR = PROJECT_ROOT / "templates" / "roles" / "types"
COMMON_TYPE_DIR = TYPES_DIR / "common"
CALLER = PurePosixPath(".github", "workflows", "verify.yml")
CALLER_TEMPLATE = TEMPLATE_PATH / f"{CALLER}{SUFFIX}"
VERIFY_WORKFLOW = "call-role-verify.yml"
LICENSE_FILE = "LICENSE"
ROLES_DIR = "roles"


def repository_name(role: str) -> str:
    """
    Args:
        role: the full role name.
    """
    return f"{REPOSITORY_PREFIX}{entity_name(role)}"


def _caller_variables(core_version: str, core_commit: str, role: str) -> dict[str, str]:
    return {
        "core_slug": CORE_SLUG,
        "verify_workflow": VERIFY_WORKFLOW,
        "core_version": core_version,
        "core_commit": core_commit,
        "role": role,
    }


def caller_template(core_root: Path, commit: str) -> str | None:
    """
    Args:
        core_root: a core git checkout.
        commit: the 40-hex core commit whose caller template is read.

    Returns:
        The caller template as *commit* holds it, or ``None`` when the
        checkout lacks the commit or the commit lacks the template.
    """
    result = subprocess.run(
        ["git", "show", f"{commit}:{CALLER_TEMPLATE}"],
        cwd=core_root,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    return result.stdout if result.returncode == 0 else None


def rendered_sha256(
    template: str, core_version: str, core_commit: str, role: str
) -> str:
    """
    Args:
        template: the caller template of the core commit the caller pins.
        core_version: the core release tag the caller pins.
        core_commit: the 40-hex commit of that tag.
        role: the full role name.

    Returns:
        The hex digest of the UTF-8 bytes *template* renders.
    """
    text = (
        environment(TEMPLATE_DIR)
        .from_string(template)
        .render(**_caller_variables(core_version, core_commit, role))
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def caller_sha256(core_version: str, core_commit: str, role: str) -> str:
    """
    Args:
        core_version: the core release tag the caller pins.
        core_commit: the 40-hex commit of that tag.
        role: the full role name.

    Returns:
        The hex digest of the caller this checkout's template renders.
    """
    template = read_text(str(PROJECT_ROOT / CALLER_TEMPLATE))
    return rendered_sha256(template, core_version, core_commit, role)


def _title(entity: str) -> str:
    return " ".join(part.capitalize() for part in entity.split("-"))


def context(manifest: Manifest) -> dict[str, Any]:
    """
    Args:
        manifest: the validated repository manifest.
    """
    entity = entity_name(manifest.role)
    return {
        **_caller_variables(manifest.core.version, manifest.core.commit, manifest.role),
        "type": manifest.type,
        "entity": entity,
        "title": _title(entity),
        "repository": repository_name(manifest.role),
        "description": manifest.description,
        "license": manifest.license,
        "maintainer": manifest.maintainer,
        "year": manifest.year,
        "required_by": manifest.required_by,
        "monitored": manifest.role.startswith(ROLE_PREFIXES),
        "topic": TOPIC,
        "core_repository": manifest.core.repository,
        "run_once": "run_once_" + manifest.role.replace("-", "_"),
        "platforms": galaxy_platforms(),
    }


def render_files(manifest: Manifest) -> dict[str, str]:
    """
    Args:
        manifest: the validated repository manifest.

    Returns:
        Repository-relative path to file content, ``LICENSE`` included.
    """
    variables = context(manifest)
    out = render_tree(TEMPLATE_DIR, variables)
    template = environment(LICENSE_DIR).get_template(
        f"{manifest.license}{LICENSE_SUFFIX}"
    )
    out[LICENSE_FILE] = template.render(**variables)
    return out


def role_files(manifest: Manifest) -> dict[str, str]:
    """
    Args:
        manifest: the validated repository manifest.

    Returns:
        Role-relative path to file content: the shared templates, overlaid
        by the templates of the manifest's type.
    """
    variables = context(manifest)
    return {
        **render_tree(COMMON_TYPE_DIR, variables),
        **render_tree(TYPES_DIR / manifest.type, variables),
    }


def collisions(manifest: Manifest) -> list[str]:
    """
    Args:
        manifest: the validated repository manifest.

    Returns:
        One ``role: <problem>`` line for an in-tree role of the same name,
        for a non-application role one per in-tree role of the same entity
        name, for a ``user`` role one per in-tree role that declares the
        entity as a user already, and one per registry role of the same name
        or entity name; the skeleton checks the in-tree entity of an
        application.
    """
    entity = entity_name(manifest.role)
    errors = [
        f"role: {manifest.role} collides with {listed}, which {MANIFEST_FILE} "
        "lists; pick another name"
        for listed in sorted(registry_roles())
        if listed == manifest.role or entity_name(listed) == entity
    ]
    for role_dir in iter_role_dirs():
        if role_dir.name == manifest.role:
            errors.append(
                f"role: {manifest.role} is an in-tree role of core; pick another name"
            )
        elif (
            manifest.type != ROLE_TYPE_APPLICATION
            and entity_name(role_dir.name) == entity
        ):
            errors.append(
                f"role: entity name '{entity}' collides with the in-tree role "
                f"{role_dir.name}"
            )
        if manifest.type == ROLE_TYPE_USER and entity in _users(role_dir):
            errors.append(
                f"role: user '{entity}' is declared by the in-tree role {role_dir.name}"
            )
    return errors


def _users(role_dir: Path) -> set[str]:
    data = load_yaml_any(str(role_dir / ROLE_FILE_META_USERS), default_if_missing={})
    return set(data) if isinstance(data, dict) else set()


def _occupied(root: Path) -> bool:
    return os.path.lexists(root) and not (root.is_dir() and not any(root.iterdir()))


def render(manifest: Manifest, target: Path, *, force: bool) -> Path:
    """
    Args:
        manifest: the validated repository manifest.
        target: the repository root; created when missing.
        force: render into a non-empty root, replacing ``roles/<role>/`` and
            every rendered file while keeping the rest.

    Returns:
        The absolute path of the repository root.

    Raises:
        RenderError: the role name clashes with the core checkout, the root is
            not empty without ``force``, or the skeleton refuses the role;
            nothing is written then.
    """
    root = Path(target).absolute()
    errors = collisions(manifest)
    if _occupied(root) and not force:
        errors.append(f"target: {root} is not empty; pass --force to render into it")
    if errors:
        raise RenderError(errors)
    files = render_files(manifest)
    roles = root / ROLES_DIR
    if manifest.type == ROLE_TYPE_APPLICATION:
        skeleton.render(
            manifest.application,
            roles,
            force=force,
            placement=Placement(
                role=manifest.role,
                license=manifest.license,
                maintainer=manifest.maintainer,
                year=manifest.year,
                required_by=manifest.required_by,
            ),
        )
    else:
        write_tree(roles / manifest.role, role_files(manifest))
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root
