"""Custom-role declarations of an inventory, validated before anything is pulled.

``custom`` and ``source`` are read from the raw inventory files and are
never rendered: a templated or tagged value could otherwise make the
controller fetch code chosen at render time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from utils.cache.yaml import TaggedValue
from utils.digests import COMMIT, SHA256
from utils.roles.categories import role_name_error
from utils.roles.custom import (
    CUSTOM_KEY,
    MANIFEST_FILE,
    SOURCE_KEY,
    is_custom,
    is_external,
)
from utils.roles.entity.name import get_entity_name

from .inventory import read_inventory

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

SOURCE_FIELDS: tuple[str, ...] = ("url", "version", "path")
PINNED_BY: str = f"pinned by {MANIFEST_FILE}"
PINNED_BY_ANY_REGISTRY: re.Pattern[str] = re.compile(r"\) pinned by meta/\S+\.yml\Z")

_JINJA = re.compile(r"{{|{%|{#")
_GIT_URL = re.compile(r"^(?:(?:https|ssh)://\S+|(?:[\w.-]+@)?[\w.-]+:(?!//)\S+)$")
_CONFLICT = object()


@dataclass(frozen=True)
class Source:
    """Where a custom role comes from.

    Args:
        url: Git URL over HTTPS or SSH, or an absolute local directory.
        version: tag or full commit SHA; ``None`` copies the working tree
            of a local directory.
        path: the role directory inside the repository.
        pinned_commit: the full commit SHA the manifest says ``version``
            resolves to; ``None`` for an inventory declaration.
    """

    url: str
    version: str | None
    path: str
    pinned_commit: str | None = None

    @property
    def local(self) -> bool:
        return Path(self.url).is_absolute()

    @property
    def commit(self) -> bool:
        return self.version is not None and any(
            pattern.fullmatch(self.version) for pattern in (COMMIT, SHA256)
        )

    def describe(self) -> str:
        """Return the source as the pull reports it, without the resolved commit."""
        if self.version is None:
            return f"{self.url} {self.path} (working tree)"
        return f"{self.url} {self.path} @ {self.version}"

    def provenance(self, commit: str) -> str:
        """Args:
            commit: the commit ``version`` resolved to.

        Returns:
            The marker's ``source`` line for this source at *commit*.
        """
        pinned = f" {PINNED_BY}" if self.pinned_commit else ""
        return f"{self.describe()} (commit {commit}){pinned}"


def read_declarations(
    inventory: Path,
    roles_dir: Path,
    pinned: Collection[str],
    listed: Collection[str],
    unbundled: Mapping[str, Source],
) -> tuple[dict[str, Source], list[str]]:
    """Return the declared external roles and every declaration error.

    Args:
        inventory: the inventory file, whose directory holds the
            ``group_vars``/``host_vars`` that set application values, or
            an inventory directory.
        roles_dir: the core ``roles/`` the external roles are placed in.
        pinned: the groups the registry pulls; such a group needs neither
            ``custom: true`` nor a ``source`` in the inventory. Only a
            deprecated ``web-app-cst-*`` group may override its pin.
        listed: every role the registry lists; a ``custom: true`` or a
            ``source`` may not claim one of their names.
        unbundled: the registry source of every ``bundled: false`` role;
            the inventory opts in with a group of that name holding at least
            one host, directly or through child groups, without ``custom``
            and ``source``, and gets exactly that source. An
            ``applications`` block alone never opts in: the service disabler
            writes such blocks for every placed role.

    Returns:
        ``({group: Source}, errors)``; each error names its group, or the
        inventory file that cannot be read, which declares nothing.
    """
    documents, groups, populated, errors = read_inventory(inventory)
    if errors:
        return {}, errors
    found = _Found()
    for group, by_key in sorted(_collect(documents).items()):
        values = _values(group, by_key, errors)
        if values is not None:
            found.add(group, values, (pinned, listed), errors)
    declared = {
        **found.declared,
        **{
            group: unbundled[group]
            for group in sorted((set(unbundled) & populated) - found.claimed)
        },
    }
    errors.extend(
        f"{group}: inventory group without applications.{group}.{CUSTOM_KEY}: true"
        for group in sorted(groups)
        if is_custom(group) and group not in {*found.marked, *pinned, *unbundled}
    )
    errors.extend(found.name_errors())
    errors.extend(official_collisions(found.claimed, listed))
    errors.extend(entity_collisions(declared, roles_dir))
    return declared, errors


@dataclass
class _Found:
    marked: set[str] = field(default_factory=set)
    private: set[str] = field(default_factory=set)
    claimed: set[str] = field(default_factory=set)
    declared: dict[str, Source] = field(default_factory=dict)

    def add(
        self,
        group: str,
        values: dict[str, object],
        registry: tuple[Collection[str], Collection[str]],
        errors: list[str],
    ) -> None:
        pinned, listed = registry
        custom = values.get(CUSTOM_KEY) is True
        if custom or (SOURCE_KEY in values and group in listed):
            self.claimed.add(group)
        if not _declares(group, values, pinned, errors):
            return
        self.marked.add(group)
        if custom:
            self.private.add(group)
        source = _declared_source(group, values, pinned, errors)
        if source is not None:
            self.declared[group] = source

    def name_errors(self) -> list[str]:
        return [
            f"{problem} (applications.{group}.{CUSTOM_KEY})"
            for group in sorted(self.private)
            if (problem := role_name_error(group))
        ]


def _values(
    group: str, by_key: dict[str, dict[str, object]], errors: list[str]
) -> dict[str, object] | None:
    values = {
        key: _agreed(group, key, by_file, errors) for key, by_file in by_key.items()
    }
    if any(value is _CONFLICT for value in values.values()):
        return None
    return values


def _declares(
    group: str, values: dict[str, object], pinned: Collection[str], errors: list[str]
) -> bool:
    custom = values.get(CUSTOM_KEY)
    if reason := unrendered(custom):
        errors.append(
            f"{group}: applications.{group}.{CUSTOM_KEY} {reason}; the pull never renders it"
        )
        return False
    return custom is True or (
        custom is None and group in pinned and SOURCE_KEY in values
    )


def _declared_source(
    group: str, values: dict[str, object], pinned: Collection[str], errors: list[str]
) -> Source | None:
    raw = values.get(SOURCE_KEY)
    if raw is None and group in pinned:
        return None
    prefix = f"{group}: applications.{group}.{SOURCE_KEY}"
    return parse_source(group, raw, prefix, errors)


def _collect(documents: dict[str, object]) -> dict[str, dict[str, dict[str, object]]]:
    found: dict[str, dict[str, dict[str, object]]] = {}
    for src, data in documents.items():
        apps = data.get("applications") if isinstance(data, dict) else None
        if not isinstance(apps, dict):
            continue
        for group, conf in apps.items():
            if not isinstance(conf, dict):
                continue
            for key in (CUSTOM_KEY, SOURCE_KEY):
                if key in conf:
                    found.setdefault(str(group), {}).setdefault(key, {})[src] = conf[
                        key
                    ]
    return found


def _agreed(
    group: str, key: str, by_file: dict[str, object], errors: list[str]
) -> object:
    values = list(by_file.values())
    if all(value == values[0] for value in values[1:]):
        return values[0]
    errors.append(
        f"{group}: applications.{group}.{key} differs between {', '.join(sorted(by_file))}"
    )
    return _CONFLICT


def unrendered(value: object) -> str | None:
    """Args:
        value: a raw declaration value, loaded without rendering.

    Returns:
        Why the pull refuses to read *value* unrendered, or ``None``.
    """
    if isinstance(value, TaggedValue):
        return f"holds a {value.tag} value"
    if isinstance(value, str):
        return "holds a Jinja expression" if _JINJA.search(value) else None
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return next(filter(None, map(unrendered, value)), None)
    return None


def parse_source(
    group: str, raw: object, prefix: str, errors: list[str]
) -> Source | None:
    """Args:
        group: the custom role's group.
        raw: the raw ``url``/``version``/``path`` mapping.
        prefix: names the mapping in every error, e.g.
            ``<group>: applications.<group>.source``.
        errors: receives every error found.

    Returns:
        The source, or ``None`` when *raw* holds an error.
    """
    if raw is None:
        errors.append(f"{prefix} is missing")
        return None
    if isinstance(raw, TaggedValue):
        errors.append(f"{prefix} holds a {raw.tag} value; the pull never renders it")
        return None
    if not isinstance(raw, dict):
        errors.append(f"{prefix} must be a mapping of {', '.join(SOURCE_FIELDS)}")
        return None
    before = len(errors)
    errors.extend(
        f"{prefix}.{name} is not a source field"
        for name in sorted(set(raw) - set(SOURCE_FIELDS))
    )
    fields: dict[str, str] = {}
    for name in SOURCE_FIELDS:
        value = raw.get(name)
        if value is None:
            continue
        if reason := unrendered(value):
            errors.append(f"{prefix}.{name} {reason}; the pull never renders it")
        elif not isinstance(value, str) or not value.strip():
            errors.append(f"{prefix}.{name} must be a non-empty string")
        else:
            fields[name] = value
    url, version, path = (fields.get(name) for name in SOURCE_FIELDS)
    if url is None and "url" not in raw:
        errors.append(f"{prefix}.url is missing")
    if url is not None:
        errors.extend(_url_errors(prefix, url))
    if (
        version is None
        and "version" not in raw
        and not (url is not None and Path(url).is_absolute())
    ):
        errors.append(f"{prefix}.version is missing")
    if path is None and "path" not in raw:
        errors.append(f"{prefix}.path is missing")
    if path is not None:
        errors.extend(_path_errors(group, prefix, PurePosixPath(path)))
    if len(errors) > before or url is None or path is None:
        return None
    return Source(url=url, version=version, path=path)


def _url_errors(prefix: str, url: str) -> list[str]:
    if embeds_credentials(url):
        return [
            (
                f"{prefix}.url embeds credentials; authenticate through the SSH "
                "agent or SSH configuration of the controller instead"
            )
        ]
    if not (Path(url).is_absolute() or _GIT_URL.match(url)):
        return [
            f"{prefix}.url is neither a Git URL over HTTPS or SSH nor an absolute local directory"
        ]
    return []


def embeds_credentials(url: str) -> bool:
    """Args:
        url: a ``source.url``.

    Returns:
        Whether *url* carries a password, or a user outside ``ssh://``.
    """
    if "://" not in url:
        return False
    try:
        parts = urlsplit(url)
        password = parts.password
    except ValueError:
        return True
    return password is not None or (
        parts.scheme != "ssh" and parts.username is not None
    )


def _path_errors(group: str, prefix: str, path: PurePosixPath) -> list[str]:
    # nocheck: project-root-import -- refuses a source.path that climbs out of its repository
    if path.is_absolute() or ".." in path.parts:
        return [f"{prefix}.path must be a relative path inside the repository"]
    if path.name != group:
        return [
            f"{prefix}.path names the role directory '{path.name}', but the group is '{group}'; core never renames a role"
        ]
    return []


def entity_collisions(declared: dict[str, Source], roles_dir: Path) -> list[str]:
    """Args:
        declared: the external roles by group.
        roles_dir: the core ``roles/`` holding the in-tree roles: every
            directory without the deprecated prefix and without a pull marker.

    Returns:
        One error per external role whose name or entity name an in-tree
        role holds; the in-tree role wins.
    """
    in_tree = {
        get_entity_name(role.name): role.name
        for role in sorted(roles_dir.iterdir())
        if role.is_dir() and not is_custom(role.name) and not is_external(role)
    }
    errors: list[str] = []
    for group in sorted(declared):
        entity = get_entity_name(group)
        if in_tree.get(entity) == group:
            errors.append(
                f"{group}: the in-tree role roles/{group} holds this name and wins; "
                "rename the external role and its application_id"
            )
        elif entity in in_tree:
            errors.append(
                f"{group}: entity name '{entity}' collides with the in-tree role {in_tree[entity]}"
            )
    return errors


def official_collisions(
    declared: Collection[str], listed: Collection[str]
) -> list[str]:
    """Args:
        declared: the groups an inventory marks with ``custom: true``, and
            the registry names it gives a ``source``.
        listed: the roles the registry lists.

    Returns:
        One error per such group whose name or entity name an official
        role holds; the registry wins. A deprecated-prefix group the
        registry lists keeps overriding its pin.
    """
    official = {get_entity_name(name): name for name in listed}
    errors: list[str] = []
    for group in sorted(declared):
        holder = official.get(get_entity_name(group))
        if holder is None or (holder == group and is_custom(group)):
            continue
        errors.append(
            f"{group}: {MANIFEST_FILE} lists the official role {holder}, which "
            f"wins over an inventory {CUSTOM_KEY} or {SOURCE_KEY}; to use the "
            f"pinned official role, declare the plain name {holder} (a host in "
            f"group {holder}, applications.{holder} without {CUSTOM_KEY} and "
            f"{SOURCE_KEY}); to keep a private role, rename it and its "
            "application_id"
        )
    return errors
