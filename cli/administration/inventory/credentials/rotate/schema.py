from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from cli.administration.inventory.provision.reset import ROTATABLE_KEY
from cli.administration.inventory.ruamel_io import load_document
from plugins.filter.docker.secret_mounts import FILE_MOUNT_KIND
from utils.manager.credential_key import CREDENTIALS_KEY, ROTATION_KEY
from utils.manager.inventory import is_credential_leaf
from utils.roles.mapping import (
    ROLE_FILE_META_SECRETS,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_TASKS_ROTATE,
    ROLE_FILE_VARS_MAIN,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

PREVIOUS_SUFFIX = "_previous"
GRACE_DAYS = 7
PAIRED_ALGORITHMS = ("vapid_private", "vapid_public")


@dataclass(frozen=True)
class Credential:
    """
    Args:
        name: dotted path below ``credentials``.
        description: the schema's own words for it.
        algorithm: generator name from the schema.
        previous: dotted path that holds the old value during the grace window.
        grace_days: days the old value stays valid before ``complete``.
        refusal: plain-words reason it cannot be rotated, empty when it can.
    """

    name: str
    description: str
    algorithm: str
    previous: str
    grace_days: int
    refusal: str


@dataclass(frozen=True)
class Role:
    """
    Args:
        directory: ``roles/<role>``.
        application_id: the id the inventory files the role under.
        credentials: every declared leaf, keyed by dotted name.
    """

    directory: Path
    application_id: str
    credentials: dict[str, Credential]

    @property
    def hook(self) -> Path | None:
        path = self.directory / ROLE_FILE_TASKS_ROTATE
        return path if path.is_file() else None

    @property
    def file_secrets(self) -> list[str]:
        volumes = load_document(self.directory / ROLE_FILE_META_VOLUMES)
        return sorted(
            str(name)
            for name, entry in volumes.items()
            if isinstance(entry, dict) and entry.get("type") == FILE_MOUNT_KIND
        )

    def unverifiable(self, *, swarm: bool) -> str:
        """
        Args:
            swarm: the inventory deploys in swarm mode.

        Returns:
            Why no generic step can prove a rotation of this role, else empty.
        """
        if self.hook or not swarm or not self.file_secrets:
            return ""
        return (
            f"{self.directory.name} mounts secrets as files "
            f"({', '.join(self.file_secrets)}) and this inventory deploys in swarm "
            "mode, where each secret is an immutable object no generic check can "
            f"compare. Ship {ROLE_FILE_TASKS_ROTATE} with a verify step that proves "
            "the running task holds the new value"
        )

    def credential(self, name: str) -> Credential:
        """
        Args:
            name: dotted credential path.

        Raises:
            SystemExit: the role declares no such credential.
        """
        if name not in self.credentials:
            known = ", ".join(sorted(self.credentials)) or "none"
            raise SystemExit(
                f"{self.directory.name} declares no credential '{name}' in "
                f"{ROLE_FILE_META_SECRETS}. Declared: {known}"
            )
        return self.credentials[name]


def _leaves(node: Any, prefix: str) -> Iterator[tuple[str, dict]]:
    for key, meta in (node or {}).items():
        name = f"{prefix}.{key}" if prefix else str(key)
        if is_credential_leaf(meta):
            yield name, meta
        elif isinstance(meta, dict):
            yield from _leaves(meta, name)


def _refusal(meta: dict, algorithm: str, previous_of: str) -> str:
    if previous_of:
        return f"it holds the previous value of '{previous_of}' during a rotation"
    if meta.get(ROTATABLE_KEY) is False:
        reason = " ".join(str(meta.get("description") or "no reason given").split())
        return f"the role pins it (rotatable: false): {reason}"
    if "default" in meta:
        return "its value comes from the 'default:' the schema names; change it there"
    if algorithm == "plain":
        return "an operator supplies it; it is not generated"
    if algorithm in PAIRED_ALGORITHMS:
        return "it is generated as a pair with another key and cannot move alone"
    return ""


def _nested(path: str, other: str) -> bool:
    return path.startswith(other + ".") or other.startswith(path + ".")


def _sharing(name: str, previous_paths: dict[str, str]) -> list[str]:
    previous = previous_paths[name]
    return sorted(
        other
        for other, path in previous_paths.items()
        if other != name and (path == previous or _nested(path, previous))
    )


def _overlapping(previous: str, leaves: dict[str, dict]) -> list[str]:
    return sorted(
        other
        for other, meta in leaves.items()
        if _nested(other, previous) or (other == previous and meta.get("default") != "")
    )


def _conflict(
    name: str, previous_paths: dict[str, str], grace_days: int, leaves: dict[str, dict]
) -> str:
    previous = previous_paths[name]
    sharing = _sharing(name, previous_paths)
    if sharing:
        return (
            f"its previous slot '{previous}' overlaps the previous slot of "
            f"{', '.join(repr(other) for other in sharing)}; give each its own"
        )
    overlapping = _overlapping(previous, leaves)
    if overlapping:
        return (
            f"its previous slot '{previous}' would overwrite the credential "
            f"{', '.join(repr(other) for other in overlapping)}; declare a "
            'dedicated slot with default: "" or pick another path'
        )
    if grace_days < 0:
        return f"its {ROTATION_KEY}.grace_days is {grace_days}; it must be 0 or more"
    return ""


def load_role(roles_dir: Path, role: str) -> Role:
    """
    Args:
        roles_dir: directory the roles live in.
        role: role directory name.

    Returns:
        The role with every credential leaf of its schema.
    """
    directory = roles_dir / role
    if not directory.is_dir():
        raise SystemExit(f"No role '{role}' under {roles_dir}")
    application_id = load_document(directory / ROLE_FILE_VARS_MAIN).get(
        "application_id"
    )
    if not application_id:
        raise SystemExit(f"{role} has no application_id in {ROLE_FILE_VARS_MAIN}")

    schema = load_document(directory / ROLE_FILE_META_SECRETS).get(CREDENTIALS_KEY)
    leaves = dict(_leaves(schema, ""))
    previous_paths: dict[str, str] = {}
    for name, meta in leaves.items():
        rotation = meta.get(ROTATION_KEY) or {}
        previous_paths[name] = str(rotation.get("previous") or name + PREVIOUS_SUFFIX)
    previous_of = {
        previous: name
        for name, previous in previous_paths.items()
        if previous in leaves
    }

    credentials: dict[str, Credential] = {}
    for name, meta in leaves.items():
        rotation = meta.get(ROTATION_KEY) or {}
        algorithm = str(meta.get("algorithm") or "plain")
        grace_days = int(rotation.get("grace_days", GRACE_DAYS))
        credentials[name] = Credential(
            name=name,
            description=str(meta.get("description") or ""),
            algorithm=algorithm,
            previous=previous_paths[name],
            grace_days=grace_days,
            refusal=_refusal(meta, algorithm, previous_of.get(name, ""))
            or _conflict(name, previous_paths, grace_days, leaves),
        )
    return Role(
        directory=directory,
        application_id=str(application_id),
        credentials=credentials,
    )
