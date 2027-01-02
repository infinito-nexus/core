"""Custom-role declarations of an inventory, validated before anything is pulled.

``custom``, ``source`` and ``fork`` are read from the raw inventory files
and are never rendered: a templated or tagged value could otherwise make
the controller fetch code chosen at render time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from utils.cache.yaml import TaggedValue
from utils.digests import COMMIT, SHA256
from utils.roles.categories import role_name_error
from utils.roles.custom import (
    CUSTOM_KEY,
    FORK_KEY,
    MANIFEST_FILE,
    RELEASE_TAG,
    SOURCE_KEY,
    is_custom,
)

from .collisions import entity_collisions, in_tree_roles, official_collisions
from .inventory import read_inventory

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

SOURCE_FIELDS: tuple[str, ...] = ("url", "version", "path")
FORK_FIELDS: tuple[str, ...] = ("url", "version")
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
        replaces: the registry source a fork stands in for; ``None`` for
            every source that is no fork.
    """

    url: str
    version: str | None
    path: str
    pinned_commit: str | None = None
    replaces: Source | None = None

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

    @property
    def replaced(self) -> str:
        if self.replaces is None:
            return ""
        return self.replaces.provenance(str(self.replaces.pinned_commit))

    def label(self, name: str) -> str:
        """Args:
            name: one of :data:`SOURCE_FIELDS`.

        Returns:
            How an error names that field to whoever wrote the declaration;
            the path of a fork is the registry's.
        """
        if self.replaces is None:
            return f"{SOURCE_KEY}.{name}"
        if name == "path":
            return f"path {self.path} (from {MANIFEST_FILE}) of the fork {self.url}"
        return f"{FORK_KEY}.{name}"


def read_declarations(
    inventory: Path,
    roles_dir: Path,
    pinned: Collection[str],
    listed: Mapping[str, Source],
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
        listed: the registry source of every role the registry lists; a
            ``custom: true`` or a ``source`` may not claim one of their
            names, a ``fork`` must name one of them and takes its path.
        unbundled: the registry source of every ``bundled: false`` role;
            the inventory opts in with a group of that name holding at least
            one host, directly or through child groups, without ``custom``
            and ``source``, and gets exactly that source or its ``fork``. An
            ``applications`` block alone never opts in: the service disabler
            writes such blocks for every placed role.

    Returns:
        ``({group: Source}, errors)``; each error names its group, or the
        inventory file that cannot be read, which declares nothing.
    """
    documents, groups, populated, errors = read_inventory(inventory)
    if errors:
        return {}, errors
    found = _Found(pinned, listed, in_tree_roles(roles_dir), errors)
    for group, by_key in sorted(_collect(documents).items()):
        values = _values(group, by_key, errors)
        if values is not None:
            found.add(group, values)
    declared = {
        **found.declared,
        **{
            group: unbundled[group]
            for group in sorted((set(unbundled) & populated) - found.claimed)
        },
        **{
            group: fork
            for group, fork in found.forks.items()
            if group in pinned or group in populated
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
    pinned: Collection[str]
    listed: Mapping[str, Source]
    in_tree: Collection[str]
    errors: list[str]
    marked: set[str] = field(default_factory=set)
    private: set[str] = field(default_factory=set)
    claimed: set[str] = field(default_factory=set)
    declared: dict[str, Source] = field(default_factory=dict)
    forks: dict[str, Source] = field(default_factory=dict)

    def add(self, group: str, values: dict[str, object]) -> None:
        if FORK_KEY in values:
            self._add_fork(group, values)
            return
        custom = values.get(CUSTOM_KEY) is True
        if custom or (SOURCE_KEY in values and group in self.listed):
            self.claimed.add(group)
        if not _declares(group, values, self.pinned, self.errors):
            return
        self.marked.add(group)
        if custom:
            self.private.add(group)
        source = _declared_source(group, values, self.pinned, self.errors)
        if source is not None:
            self.declared[group] = source

    def _add_fork(self, group: str, values: dict[str, object]) -> None:
        self.marked.add(group)
        prefix = f"{group}: applications.{group}.{FORK_KEY}"
        if refusal := self._fork_refusal(group, values):
            self.errors.append(f"{prefix} {refusal}")
            return
        fork = _parse_fork(
            group, values[FORK_KEY], prefix, self.errors, self.listed[group]
        )
        if fork is not None:
            self.forks[group] = fork

    def _fork_refusal(self, group: str, values: dict[str, object]) -> str | None:
        if group not in self.listed:
            if group in self.in_tree:
                return (
                    "names a role inside core, and only a role "
                    f"{MANIFEST_FILE} lists runs from a fork of its own; change "
                    f"roles/{group} in a fork of core and deploy from that checkout"
                )
            return (
                f"needs a role {MANIFEST_FILE} lists, and it lists no {group}; a "
                f"private role names its repository under applications.{group}."
                f"{SOURCE_KEY} beside {CUSTOM_KEY}: true, otherwise check the name"
            )
        if values.get(CUSTOM_KEY) not in (None, False) or SOURCE_KEY in values:
            return (
                f"excludes {CUSTOM_KEY} and {SOURCE_KEY}; keep {FORK_KEY} alone to "
                "run your fork of the official role"
            )
        return None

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
    return parse_source(group, raw, prefix, errors, None)


def _collect(documents: dict[str, object]) -> dict[str, dict[str, dict[str, object]]]:
    found: dict[str, dict[str, dict[str, object]]] = {}
    for src, data in documents.items():
        apps = data.get("applications") if isinstance(data, dict) else None
        if not isinstance(apps, dict):
            continue
        for group, conf in apps.items():
            if not isinstance(conf, dict):
                continue
            for key in (CUSTOM_KEY, SOURCE_KEY, FORK_KEY):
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


def _parse_fork(
    group: str, raw: object, prefix: str, errors: list[str], official: Source
) -> Source | None:
    fork = parse_source(group, raw, prefix, errors, official.path)
    if fork is None:
        return None
    if fork.version is not None and not (
        RELEASE_TAG.fullmatch(fork.version) or COMMIT.fullmatch(fork.version)
    ):
        errors.append(
            f"{prefix}.version '{fork.version}' is neither a release tag vX.Y.Z "
            "nor a full 40-hex commit SHA"
        )
        return None
    return replace(fork, replaces=official)


def parse_source(
    group: str,
    raw: object,
    prefix: str,
    errors: list[str],
    path: str | None,
) -> Source | None:
    """Args:
        group: the custom role's group.
        raw: the raw ``url``/``version``/``path`` mapping.
        prefix: names the mapping in every error, e.g.
            ``<group>: applications.<group>.source``.
        errors: receives every error found.
        path: the role directory the registry fixes for a fork, whose
            mapping states no ``path``; ``None`` reads it from *raw*.

    Returns:
        The source, or ``None`` when *raw* holds an error.
    """
    if raw is None:
        errors.append(f"{prefix} is missing")
        return None
    if isinstance(raw, TaggedValue):
        errors.append(f"{prefix} holds a {raw.tag} value; the pull never renders it")
        return None
    names = SOURCE_FIELDS if path is None else FORK_FIELDS
    if not isinstance(raw, dict):
        errors.append(f"{prefix} must be a mapping of {', '.join(names)}")
        return None
    before = len(errors)
    kind = (
        "source field" if path is None else f"fork field; known are {', '.join(names)}"
    )
    errors.extend(
        f"{prefix}.{name} is not a {kind}"
        for name in sorted(map(str, set(raw) - set(names)))
    )
    fields: dict[str, str] = {}
    for name in names:
        value = raw.get(name)
        if value is None:
            continue
        if reason := unrendered(value):
            errors.append(f"{prefix}.{name} {reason}; the pull never renders it")
        elif not isinstance(value, str) or not value.strip():
            errors.append(f"{prefix}.{name} must be a non-empty string")
        else:
            fields[name] = value
    url, version = fields.get("url"), fields.get("version")
    path = fields.get("path") if path is None else path
    if raw.get("url") is None:
        errors.append(f"{prefix}.url is missing")
    if url is not None:
        errors.extend(_url_errors(prefix, url))
    if raw.get("version") is None and not (url is not None and Path(url).is_absolute()):
        errors.append(f"{prefix}.version is missing")
    if path is None and raw.get("path") is None:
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
