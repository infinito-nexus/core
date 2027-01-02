from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from utils.annotations.suppress import is_suppressed_at
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml
from utils.digests import COMMIT
from utils.docker.image.architecture_tags import architecture_tags
from utils.docker.registry import manifest_exists
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.security.suppressions import drop_image_tag_entries
from utils.update import checksum, rolling
from utils.update.addons import GITHUB_RELEASES_CATALOG, iter_addon_files
from utils.update.base import is_maintained, is_semver, newer_version
from utils.update.pins import (
    UPDATE_KEY,
    addon_line,
    archive_index,
    bump_archive,
    holder_of,
    key_line,
    names_version,
    value_at,
)
from utils.update.pip import fetch_pypi_versions
from utils.update.repository import git_ls_remote_tags, git_ref_resolves
from utils.update.upstream import (
    COMMIT_PLACEHOLDER,
    http_regex_versions,
    npm_versions,
    registry_v2_tags,
    release_commit,
    script_versions,
)

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

NOCHECK_MARKER = "version-source"
UNWATCHED_MARKER = "unwatched-version"
DEFAULT_KEY = "version"
REF_KEY = "ref"
RELEASE_COMMIT = "release_commit"
TYPES = (
    "git_tags",
    "registry_tags",
    "npm",
    "pypi",
    "http_regex",
    "script",
    RELEASE_COMMIT,
)


@dataclass(frozen=True)
class VersionSourceEntry:
    """One pin and the upstream it declares.

    Args:
        role: role that carries the pin.
        entity: service entity in ``meta/services.yml``, or the addon id.
        key: path of the pin below the entity, such as ``version`` or
            ``upstream.version``.
        current: pinned version.
        source: the ``update:`` block.
        config_path: file that carries the pin.
        line: 1-indexed line of the pin.
        addon: whether the pin sits in ``meta/addons/<id>.yml``.
        image: image the pin tags when it is the entity's ``version``, pulled
            directly or as the base of a ``custom`` build; a bump to a tag
            its registry answers 404 for is withheld, an indeterminate answer
            does not block it.
        rewrites: the entity's ``architecture_tags``; the tag of every
            architecture in it is asked for like the pin itself.
        repository: repository the pin checks out when it is the entity's
            ``ref``; a bump to a name it lists as neither branch nor tag, or
            one the lookup cannot confirm, is withheld.
    """

    role: str
    entity: str
    key: str
    current: str
    source: dict[str, Any]
    config_path: Path
    line: int
    addon: bool = False
    image: str = ""
    rewrites: dict[str, Any] | None = None
    repository: str = ""


@dataclass(frozen=True)
class VersionSourceUpdate:
    entry: VersionSourceEntry
    latest: str


def candidates(entry: VersionSourceEntry, repo_root: Path) -> list[str]:
    """Return every upstream version the entry's declared source offers.

    ``match`` keeps only the versions carrying that prefix, and ``strip``
    removes it again, so a pin without the upstream's ``v`` stays without it.
    """
    source = entry.source
    kind = source.get("type")
    match = str(source.get("match", ""))
    if kind == "git_tags":
        found = git_ls_remote_tags(str(source["repository"]))
    elif kind == "registry_tags":
        found = registry_v2_tags(str(source["image"]), match)
    elif kind == "npm":
        found = npm_versions(str(source["package"]))
    elif kind == "pypi":
        found = fetch_pypi_versions(str(source["package"]))
    elif kind == "http_regex":
        found = http_regex_versions(
            source["url"],
            str(source["pattern"]),
            str(source.get("template", "")),
        )
    elif kind == "script":
        found = script_versions(
            repo_root, entry.role, str(source["path"]), entry.current
        )
    else:
        return []
    if match:
        found = [version for version in found if version.startswith(match)]
        if source.get("strip"):
            found = [version.removeprefix(match) for version in found]
    return found


def _archive(spec: Any) -> str:
    """Return the ``config.archive`` URL of an addon, or an empty string."""
    config = spec.get("config") if isinstance(spec, dict) else None
    return str(config.get("archive", "")) if isinstance(config, dict) else ""


def addon_sources(spec: Any) -> list[dict[str, Any]]:
    """Return the version sources an addon declares.

    Args:
        spec: root mapping of a ``meta/addons/<id>.yml`` file.
    """
    declared = spec.get(UPDATE_KEY) if isinstance(spec, dict) else None
    if not isinstance(declared, dict):
        return []
    if "type" in declared:
        return [declared]
    if (
        declared.get("monitored")
        and declared.get("catalog") == GITHUB_RELEASES_CATALOG
        and declared.get("upstream_id")
    ):
        repository = f"https://github.com/{declared['upstream_id']}.git"
        return [{**declared, "type": "git_tags", "repository": repository}]
    return []


def _monitored_pin(spec: Any) -> str:
    """Return the version a monitored addon pins, or an empty string."""
    declared = spec.get(UPDATE_KEY) if isinstance(spec, dict) else None
    if not isinstance(declared, dict) or not declared.get("monitored"):
        return ""
    return str(spec.get(DEFAULT_KEY) or "").strip()


def _not_semver(label: str, pinned: Any) -> str:
    return (
        f"{label}: '{pinned}' is not a semver, so no upstream version orders "
        "above it and the pin never moves"
    )


def _pin_problems(label: str, pinned: str, source: dict[str, Any]) -> list[str]:
    """Return what keeps the pinned value itself from being moved.

    Args:
        label: ``<role>/<entity>.<key>`` as it appears in the message.
        pinned: the pinned value.
        source: the ``update:`` block.
    """
    if source.get("type") != RELEASE_COMMIT:
        return [] if is_semver(pinned) else [_not_semver(label, pinned)]
    before, placeholder, after = str(source.get("template", "")).partition(
        COMMIT_PLACEHOLDER
    )
    if not placeholder:
        return [f"{label}: update.template must carry '{COMMIT_PLACEHOLDER}'"]
    commit = pinned.removeprefix(before).removesuffix(after)
    if pinned != f"{before}{commit}{after}" or not COMMIT.fullmatch(commit):
        return [
            (
                f"{label}: '{pinned}' does not name a commit the way update.template "
                "writes it, so no release is found for it"
            )
        ]
    return []


def _left_behind(config: dict[str, Any], key: str) -> list[str]:
    """Return the keys beside a pin whose text repeats the pinned version.

    Args:
        config: mapping that carries the pin.
        key: path of the pin below *config*.
    """
    holder, name = holder_of(config, key)
    pinned = str(value_at(config, key))
    if not isinstance(holder, dict) or "." not in pinned:
        return []
    return [
        str(other)
        for other, value in holder.items()
        if other != name
        and isinstance(value, str)
        and not is_semver(value)
        and names_version(value, pinned)
    ]


def _declaration_problems(
    label: str, config: dict[str, Any], source: Any, owner: str
) -> list[str]:
    """Return what keeps one ``update:`` block from resolving.

    Args:
        label: ``<role>/<entity>`` as it appears in the message.
        config: mapping that carries the pin.
        source: the ``update:`` block.
        owner: what ``config`` is, ``entity`` or ``addon``.
    """
    if not isinstance(source, dict):
        return [f"{label}: update entry is not a mapping"]
    problems: list[str] = []
    key = str(source.get("key", DEFAULT_KEY))
    pinned = value_at(config, key)
    if pinned is None:
        problems.append(f"{label}: update.key '{key}' names no key of the {owner}")
    else:
        problems += _pin_problems(f"{label}.{key}", str(pinned), source)
    if source.get("type") not in TYPES:
        problems.append(
            f"{label}.{key}: unknown update.type "
            f"'{source.get('type')}', expected one of {', '.join(TYPES)}"
        )
    problems += checksum.problems(label, key, config, source)
    archive = _archive(config) if owner == "addon" else ""
    if archive and str(pinned or "") not in archive:
        problems.append(
            f"{label}.{key}: config.archive does not carry the pinned version, "
            "so a bump would move only one of the two"
        )
    if owner == "entity" and pinned is not None:
        problems += [
            f"{label}.{key}: '{other}' beside it repeats the pinned version, so a "
            "bump would move only one of the two; read the version from the pin"
            for other in _left_behind(config, key)
        ]
    return problems


def invalid_declarations(repo_root: Path) -> list[str]:
    """Return one message per ``update:`` block that cannot be resolved.

    A block naming a key the entity does not carry, a type the resolver does
    not know, or a pin that is not a semver would otherwise move nothing and
    say nothing. A monitored addon the resolver does not read is held to the
    same semver rule.

    Args:
        repo_root: repository root.
    """
    problems: list[str] = []
    for config_path in sorted(
        (repo_root / "roles").glob(f"*/{ROLE_FILE_META_SERVICES}")
    ):
        role = config_path.parts[-3]
        for entity, config in (load_yaml(str(config_path)) or {}).items():
            declared = config.get(UPDATE_KEY) if isinstance(config, dict) else None
            if declared is None:
                continue
            sources = declared if isinstance(declared, list) else [declared]
            for source in sources:
                problems += _declaration_problems(
                    f"{role}/{entity}", config, source, "entity"
                )
    for role, addon_path in iter_addon_files(repo_root / "roles"):
        spec = load_yaml(str(addon_path))
        label = f"{role}/addons/{addon_path.stem}"
        sources = addon_sources(spec)
        for source in sources:
            problems += _declaration_problems(label, spec, source, "addon")
        pinned = "" if sources else _monitored_pin(spec)
        if pinned and not is_semver(pinned):
            problems.append(_not_semver(f"{label}.{DEFAULT_KEY}", pinned))
    return problems


def addon_entries(repo_root: Path) -> list[VersionSourceEntry]:
    """Return every addon version source that is not suppressed.

    Args:
        repo_root: repository root.
    """
    roles_root = repo_root / "roles"
    entries: list[VersionSourceEntry] = []
    for role, addon_path in iter_addon_files(roles_root):
        if not is_maintained(roles_root, role):
            continue
        spec = load_yaml(str(addon_path))
        lines = read_text(str(addon_path)).splitlines()
        for source in addon_sources(spec):
            key = str(source.get("key", DEFAULT_KEY))
            current = str(value_at(spec, key) or "").strip()
            line = addon_line(lines, key)
            if not current or line is None:
                continue
            if any(
                is_suppressed_at(lines, line, marker)
                for marker in (NOCHECK_MARKER, UNWATCHED_MARKER)
            ):
                continue
            entries.append(
                VersionSourceEntry(
                    role=role,
                    entity=addon_path.stem,
                    key=key,
                    current=current,
                    source=source,
                    config_path=addon_path,
                    line=line,
                    addon=True,
                )
            )
    return entries


def service_entries(repo_root: Path) -> list[VersionSourceEntry]:
    """Return every ``meta/services.yml`` version source that is not suppressed.

    Args:
        repo_root: repository root.
    """
    roles_root = repo_root / "roles"
    entries: list[VersionSourceEntry] = []
    for config_path in sorted(roles_root.glob(f"*/{ROLE_FILE_META_SERVICES}")):
        role = config_path.parts[-3]
        if not is_maintained(roles_root, role):
            continue
        lines = read_text(str(config_path)).splitlines()
        for entity, config in (load_yaml(str(config_path)) or {}).items():
            declared = config.get(UPDATE_KEY) if isinstance(config, dict) else None
            sources = declared if isinstance(declared, list) else [declared]
            for source in sources:
                if not isinstance(source, dict):
                    continue
                key = str(source.get("key", DEFAULT_KEY))
                current = str(value_at(config, key) or "").strip()
                line = key_line(lines, str(entity), key)
                if not current or line is None:
                    continue
                if is_suppressed_at(lines, line, NOCHECK_MARKER):
                    continue
                entries.append(
                    VersionSourceEntry(
                        role=role,
                        entity=str(entity),
                        key=key,
                        current=current,
                        source=source,
                        config_path=config_path,
                        line=line,
                        image=config.get("image", "") if key == DEFAULT_KEY else "",
                        rewrites=config.get("architecture_tags"),
                        repository=str(config.get("repository", ""))
                        if key == REF_KEY
                        else "",
                    )
                )
    return entries


def collect_entries(repo_root: Path) -> list[VersionSourceEntry]:
    """Return every declared version source that is not suppressed."""
    return service_entries(repo_root) + addon_entries(repo_root)


def _ref_resolves(entry: VersionSourceEntry, ref: str) -> bool:
    resolved = git_ref_resolves(entry.repository, ref)
    if not resolved:
        answer = (
            "lists no branch or tag of that name"
            if resolved is False
            else "could not be queried"
        )
        print(
            f"[source] WARN {entry.role}/{entry.entity}.{entry.key}: "
            f"{entry.repository} {answer}; withholding {entry.current} -> {ref}",
            file=sys.stderr,
        )
    return bool(resolved)


def _newest(entry: VersionSourceEntry, repo_root: Path) -> str | None:
    source = entry.source
    if source.get("type") == RELEASE_COMMIT:
        return release_commit(
            str(source["repository"]), str(source["template"]), entry.current
        )
    return newer_version(
        entry.current,
        candidates(entry, repo_root),
        assembled=bool(source.get("template")),
    )


def _lacks_image(entry: VersionSourceEntry, version: str) -> bool:
    tags = [version, *architecture_tags(version, entry.rewrites).values()]
    return any(manifest_exists(entry.image, tag) is False for tag in tags)


def outdated(
    entries: Iterable[VersionSourceEntry], repo_root: Path
) -> list[VersionSourceUpdate]:
    """Return one update per entry whose source offers a newer version."""
    updates: list[VersionSourceUpdate] = []
    for entry in entries:
        newest = _newest(entry, repo_root)
        if not newest:
            continue
        if entry.image and _lacks_image(entry, newest):
            continue
        if entry.repository and not _ref_resolves(entry, newest):
            continue
        updates.append(VersionSourceUpdate(entry=entry, latest=newest))
    return updates


def find_outdated_updates(repo_root: Path, pins: str) -> list[VersionSourceUpdate]:
    """Return every declared source that moved ahead of its pin.

    Args:
        repo_root: repository root.
        pins: the run's mode from :data:`utils.update.rolling.MODES`; only
            the pins :func:`utils.update.rolling.select` keeps are looked up.
    """
    return outdated(rolling.select(collect_entries(repo_root), pins), repo_root)


def apply_updates(updates: Iterable[VersionSourceUpdate]) -> list[Path]:
    """Rewrite every pin to its newer version and return the changed files."""
    changed: list[Path] = []
    moved: dict[Path, list[str]] = {}
    for update in updates:
        path = update.entry.config_path
        lines = path.read_text(  # nocheck: cache-read  read-modify-write: a cached read serves the pre-write content when two pins of one file are bumped in the same run
            encoding="utf-8"
        ).splitlines(keepends=True)
        index = update.entry.line - 1
        lines[index] = lines[index].replace(update.entry.current, update.latest, 1)
        archive = archive_index(lines) if update.entry.addon else None
        if archive is not None:
            lines[archive] = bump_archive(
                lines[archive], update.entry.current, update.latest
            )
        checksum.rewrite(
            lines,
            "" if update.entry.addon else update.entry.entity,
            update.entry.source,
            update.latest,
        )
        path.write_text("".join(lines), encoding="utf-8")
        if path not in changed:
            changed.append(path)
        if not update.entry.addon and update.entry.key == DEFAULT_KEY:
            moved.setdefault(path, []).append(update.entry.entity)
    for path, services in moved.items():
        lines = path.read_text(  # nocheck: cache-read  read-modify-write of the file the loop above just rewrote
            encoding="utf-8"
        ).splitlines(keepends=True)
        for service in services:
            lines = drop_image_tag_entries(lines, service)
        path.write_text("".join(lines), encoding="utf-8")
    return changed
