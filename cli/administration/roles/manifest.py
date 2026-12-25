from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from yaml import YAMLError

from utils.cache.yaml import load_yaml_tagged
from utils.digests import COMMIT, SHA256
from utils.licensing.rights import table as licence_table
from utils.roles.categories import role_name_error
from utils.roles.custom import (
    MANIFEST_COMMIT_KEY,
    MANIFEST_FILE,
    RELEASE_TAG,
    is_custom,
)
from utils.roles.entity.name import get_entity_name

from .collisions import entity_collisions
from .declaration import (
    SOURCE_FIELDS,
    Source,
    embeds_credentials,
    parse_source,
    read_declarations,
    unrendered,
)

if TYPE_CHECKING:
    from pathlib import Path

BUNDLED_KEY: str = "bundled"
STATUSES: tuple[str, ...] = ("verified", "incompatible", "deprecated")
INFINITO_FIELDS: tuple[str, ...] = ("version", "commit")
VERIFIED_FIELDS: tuple[str, ...] = ("run", "at", "jobs_sha256")
REGISTRY_FIELDS: tuple[str, ...] = (
    "description",
    "infinito",
    "license",
    "maintainer",
    "status",
    "verified",
    BUNDLED_KEY,
)
MANIFEST_FIELDS: tuple[str, ...] = (
    *SOURCE_FIELDS,
    MANIFEST_COMMIT_KEY,
    *REGISTRY_FIELDS,
)

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


@dataclass(frozen=True)
class Registry:
    """
    Args:
        pinned: the source of every ``bundled: true`` entry, which every
            pull places, by role.
        unbundled: the source of every ``bundled: false`` entry, which a
            pull places only when a host joins the group of the role.
        listed: every valid entry, pulled or not.
        fields: the registry fields every valid entry states, by role.
    """

    pinned: dict[str, Source]
    unbundled: dict[str, Source]
    listed: frozenset[str]
    fields: dict[str, dict]

    @property
    def sources(self) -> dict[str, Source]:
        return {**self.pinned, **self.unbundled}


def read_manifest(manifest: Path, roles_dir: Path) -> tuple[Registry, list[str]]:
    """Args:
        manifest: the ``meta/official_roles.yml`` of the core checkout; a
            missing file lists nothing.
        roles_dir: the core ``roles/`` the external roles are placed in.

    Returns:
        ``(registry, errors)``; every pinned source carries the commit its
        tag must resolve to, and each error names its role or the file.
    """
    data, errors = _load(manifest)
    if not data:
        return Registry({}, {}, frozenset(), {}), errors
    return _registry(data, roles_dir)


def _load(manifest: Path) -> tuple[dict, list[str]]:
    if not manifest.is_file():
        return {}, []
    try:
        data = load_yaml_tagged(manifest)
    except (OSError, ValueError, YAMLError) as exc:
        return {}, [f"{manifest}: cannot read {MANIFEST_FILE} ({exc})"]
    if data and not isinstance(data, dict):
        return {}, [f"{manifest}: {MANIFEST_FILE} must map a role name to its entry"]
    return data or {}, []


def _registry(data: dict, roles_dir: Path) -> tuple[Registry, list[str]]:
    listed: dict[str, Source] = {}
    fields: dict[str, dict] = {}
    bundled: set[str] = set()
    errors: list[str] = []
    for group, raw in sorted(data.items(), key=lambda item: str(item[0])):
        entry = _entry(str(group), raw, errors)
        if entry is not None:
            listed[str(group)] = entry[0]
            fields[str(group)] = {
                name: raw[name] for name in REGISTRY_FIELDS if name in raw
            }
            if entry[1]:
                bundled.add(str(group))
    errors.extend(entity_collisions(listed, roles_dir))
    errors.extend(_registry_collisions(listed))
    pinned = {group: source for group, source in listed.items() if group in bundled}
    unbundled = {
        group: source for group, source in listed.items() if group not in bundled
    }
    return Registry(pinned, unbundled, frozenset(listed), fields), errors


def read_registered_declarations(
    inventory: Path, roles_dir: Path
) -> tuple[dict[str, Source], list[str]]:
    """Args:
        inventory: the inventory file or directory.
        roles_dir: the core ``roles/``; the registry is the
            ``meta/official_roles.yml`` beside it.

    Returns:
        :func:`read_declarations` of *inventory* against the registry, with
        the registry's own errors first.
    """
    registry, errors = read_manifest(roles_dir.parent / MANIFEST_FILE, roles_dir)
    declared, inventory_errors = read_declarations(
        inventory, roles_dir, registry.pinned, registry.sources, registry.unbundled
    )
    return declared, [*errors, *inventory_errors]


def entry_errors(group: str, raw: object) -> list[str]:
    """
    Args:
        group: the role an entry is keyed by.
        raw: the entry as :data:`MANIFEST_FILE` would hold it.

    Returns:
        Every validation error of the entry alone, each naming the role and
        field; the collisions with other roles are not checked.
    """
    errors: list[str] = []
    _entry(group, raw, errors)
    return errors


def _entry(group: str, raw: object, errors: list[str]) -> tuple[Source, bool] | None:
    prefix = f"{group}: {MANIFEST_FILE} {group}"
    if not isinstance(raw, dict):
        errors.append(f"{prefix} must be a mapping of {', '.join(MANIFEST_FIELDS)}")
        return None
    before = len(errors)
    if problem := role_name_error(group):
        errors.append(f"{problem} ({MANIFEST_FILE})")
    fields = {
        name: value
        for name, value in raw.items()
        if name not in (MANIFEST_COMMIT_KEY, *REGISTRY_FIELDS)
    }
    source = parse_source(group, fields, prefix, errors, None)
    errors.extend(_public_url_errors(prefix, fields.get("url")))
    errors.extend(_version_errors(prefix, source))
    commit = raw.get(MANIFEST_COMMIT_KEY)
    errors.extend(_commit_errors(prefix, commit))
    errors.extend(_registry_errors(prefix, raw, required=not is_custom(group)))
    if source is None or len(errors) > before:
        return None
    bundled = raw[BUNDLED_KEY] if BUNDLED_KEY in raw else is_custom(group)
    return replace(source, pinned_commit=commit), bundled


def _version_errors(prefix: str, source: Source | None) -> list[str]:
    if source is None:
        return []
    if source.version is None:
        return [f"{prefix}.version is missing"]
    if not RELEASE_TAG.fullmatch(source.version):
        reason = (
            f"{prefix}.version '{source.version}' is no release tag vX.Y.Z; a "
            "moving tag, a prerelease or a commit is refused, the commit goes "
            f"into {MANIFEST_COMMIT_KEY}"
        )
        return [reason]
    return []


def _registry_errors(prefix: str, raw: dict, required: bool) -> list[str]:
    errors: list[str] = []
    for name in REGISTRY_FIELDS:
        if name not in raw:
            if required:
                errors.append(f"{prefix}.{name} is missing")
            continue
        value = raw[name]
        if reason := unrendered(value):
            errors.append(f"{prefix}.{name} {reason}; the pull never renders it")
        else:
            errors.extend(_field_errors(f"{prefix}.{name}", name, value))
    return errors


def _field_errors(name: str, field: str, value: object) -> list[str]:
    if field == BUNDLED_KEY:
        return [] if isinstance(value, bool) else [f"{name} must be true or false"]
    if field == "infinito":
        return _mapping_errors(name, value, INFINITO_FIELDS, _infinito_errors)
    if field == "verified":
        return _mapping_errors(name, value, VERIFIED_FIELDS, _verified_errors)
    return _text_errors(name, field, value)


def _text_errors(name: str, field: str, value: object) -> list[str]:
    if not isinstance(value, str) or not value.strip():
        return [f"{name} must be a non-empty string"]
    if field == "license" and value not in licence_table():
        return [f"{name} '{value}' is no SPDX id of meta/licenses.yml"]
    if field == "status" and value not in STATUSES:
        return [f"{name} '{value}' is none of {', '.join(STATUSES)}"]
    return []


def _mapping_errors(name, value, fields, check) -> list[str]:
    if not isinstance(value, dict):
        return [f"{name} must be a mapping of {', '.join(fields)}"]
    errors = [
        f"{name}.{key} is not a field of {name}"
        for key in sorted(set(map(str, value)) - set(fields))
    ]
    for key in fields:
        if key not in value:
            errors.append(f"{name}.{key} is missing")
        else:
            errors.extend(check(f"{name}.{key}", key, value[key]))
    return errors


def _infinito_errors(name: str, key: str, value: object) -> list[str]:
    if key == "version" and not (
        isinstance(value, str) and RELEASE_TAG.fullmatch(value)
    ):
        return [f"{name} must be the core release tag vX.Y.Z or X.Y.Z the role targets"]
    if key == "commit" and not (isinstance(value, str) and COMMIT.fullmatch(value)):
        return [f"{name} must be the full 40-hex core commit SHA"]
    return []


def _verified_errors(name: str, key: str, value: object) -> list[str]:
    if key == "run":
        parts = urlsplit(value) if isinstance(value, str) else None
        if parts is None or parts.scheme != "https" or not parts.hostname:
            return [f"{name} must be the https URL of the verify run"]
        return []
    if key == "at":
        return [] if _is_date(value) else [f"{name} must be a date YYYY-MM-DD"]
    if not (isinstance(value, str) and SHA256.fullmatch(value)):
        return [f"{name} must be the 64-hex sha256 of the run's job list"]
    return []


def _is_date(value: object) -> bool:
    if isinstance(value, dt.datetime):
        return False
    if isinstance(value, dt.date):
        return True
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        return False
    try:
        dt.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _registry_collisions(listed: dict[str, Source]) -> list[str]:
    owners: dict[str, str] = {}
    errors: list[str] = []
    for group in sorted(listed):
        entity = get_entity_name(group)
        if entity in owners:
            errors.append(
                f"{group}: {MANIFEST_FILE} entity name '{entity}' is already held "
                f"by {owners[entity]}; rename one of the two roles"
            )
        else:
            owners[entity] = group
    return errors


def _public_url_errors(prefix: str, url: object) -> list[str]:
    if not isinstance(url, str) or unrendered(url) or embeds_credentials(url):
        return []
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname:
        return []
    return [
        f"{prefix}.url must be the https URL of a public repository; a private role is declared in the inventory"
    ]


def _commit_errors(prefix: str, commit: object) -> list[str]:
    name = f"{prefix}.{MANIFEST_COMMIT_KEY}"
    if commit is None:
        return [f"{name} is missing"]
    if reason := unrendered(commit):
        return [f"{name} {reason}; the pull never renders it"]
    if not isinstance(commit, str) or not COMMIT.fullmatch(commit):
        return [f"{name} must be the full 40-hex commit SHA the tag resolves to"]
    return []
