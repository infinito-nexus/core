from __future__ import annotations

import functools
import re
import subprocess
from typing import TYPE_CHECKING, NamedTuple

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.github.variant.markers import broken_baselines
from utils.modes import KUBERNETES
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VARIANTS,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path
    from typing import Any

RELEASE_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")

BASELINE_FLOOR = "v16.2.0"

# Exception: at most three digits, so a date version such as 2026.11 reads as no major.
_MAJOR = re.compile(r"^v?(\d{1,3})(?=[.\-_+]|$)")

_RELEASE = re.compile(r"^v?(\d{1,3}(?:\.\d+)*)(?:[-_+].*)?$")

DEPENDENCY_FIELDS = (("image", "version"), ("repository", "ref"))

LOWER_MAJOR = "major"

SAME_MAJOR = "minor"

_VERSIONS_SEPARATOR = ","

_PAIR_SEPARATOR = ">"

_NAME_SEPARATOR = "="

# Exception: split, so the stacks lint does not take these ls-tree probes for runs.
PASS_ONE_ENTRIES = {
    mode: "/".join(parts)
    for mode, parts in (
        ("compose", ("scripts/tests/deploy/ci", "dedicated.sh")),
        ("host", ("scripts/tests/deploy/ci", "dedicated.sh")),
        ("swarm", ("utils/tests/swarm", "matrix.py")),
    )
}

ARCHITECTURE_ENTRIES = {"arm64": "cli/meta/ci/architectures.py"}


class Dependency(NamedTuple):
    """Attributes:
    path: dotted key path of the entry inside ``meta/services.yml``.
    name: the image or repository it pulls.
    version: the version or ref it pins.
    """

    path: str
    name: str
    version: str


class Selection(NamedTuple):
    """Attributes:
    dependency: the dependency's dotted key path.
    name: the image or repository.
    baseline: its version in the candidate tag.
    current: its version at ``HEAD``.
    tag: the candidate tag: the newest release tag carrying a lower major
        (:data:`LOWER_MAJOR`), else the oldest one carrying a lower version
        of the same major (:data:`SAME_MAJOR`).
    rule: which of the two rules picked *tag*.
    origin: its version in the role's baseline tag, empty when that tag
        does not carry it.
    """

    dependency: str
    name: str
    baseline: str
    current: str
    tag: str
    rule: str = LOWER_MAJOR
    origin: str = ""


class Baseline(NamedTuple):
    """Attributes:
    role: the role id.
    tag: the release pass 1 deploys, empty when the role has none: the
        oldest candidate, or the newest release of a ``latest`` run.
    selections: every dependency that found a candidate, oldest tag first.
    skipped: ``(tag, reason)`` per tag that offered a candidate, or that a
        ``latest`` run would have taken, but is marked broken in a
        ``meta/migration.yml``, newest first; with an
        empty *tag* it names why no baseline is left.
    """

    role: str
    tag: str
    selections: tuple[Selection, ...]
    skipped: tuple[tuple[str, str], ...] = ()


def major(version: Any) -> int | None:
    match = _MAJOR.match(str(version).strip())
    return int(match.group(1)) if match else None


def release(version: Any) -> tuple[int, ...] | None:
    """Returns:
    the numeric parts of *version* (``15.8-alpine`` -> ``(15, 8)``), ``None``
    when it cannot be ordered.
    """
    match = _RELEASE.match(str(version).strip())
    return tuple(int(part) for part in match.group(1).split(".")) if match else None


def candidate_rule(old: str, new: str) -> str | None:
    """Args:
        old: the dependency's version in a release tag.
        new: its version at ``HEAD``.

    Returns:
        :data:`LOWER_MAJOR`, :data:`SAME_MAJOR` when *old* is a lower version
        of the same major, or ``None`` when *old* is no candidate.
    """
    old_major, new_major = major(old), major(new)
    if old_major is None or new_major is None or old_major > new_major:
        return None
    if old_major < new_major:
        return LOWER_MAJOR
    old_parts, new_parts = release(old), release(new)
    if old_parts is None or new_parts is None:
        return None
    width = max(len(old_parts), len(new_parts))
    padded_old = old_parts + (0,) * (width - len(old_parts))
    padded_new = new_parts + (0,) * (width - len(new_parts))
    return SAME_MAJOR if padded_old < padded_new else None


def dependencies(services: Any, prefix: str = "") -> dict[str, Dependency]:
    """Args:
        services: the parsed document, or any node inside it.
        prefix: the dotted path of *services* itself.

    Returns:
        the dependencies keyed by dotted path.
    """
    found: dict[str, Dependency] = {}
    if not isinstance(services, dict):
        return found
    for name_field, version_field in DEPENDENCY_FIELDS:
        name, version = services.get(name_field), services.get(version_field)
        if isinstance(name, str) and name and version not in (None, ""):
            found[prefix] = Dependency(prefix, name, str(version))
            break
    for key, value in services.items():
        if isinstance(value, dict):
            found.update(dependencies(value, f"{prefix}.{key}" if prefix else key))
    return found


def tag_key(tag: str) -> tuple[int, int, int]:
    match = RELEASE_TAG.match(tag)
    if match is None:
        raise ValueError(f"not a release tag: {tag!r}")
    first, second, third = match.groups()
    return int(first), int(second), int(third)


def _candidates(
    tag: str,
    before: dict[str, Dependency],
    pending: dict[str, Dependency],
    picked: Mapping[str, Selection],
) -> list[Selection]:
    found = []
    for path, dep in pending.items():
        old = before.get(path)
        if path in picked or old is None or old.name != dep.name:
            continue
        rule = candidate_rule(old.version, dep.version)
        if rule is not None:
            found.append(Selection(path, dep.name, old.version, dep.version, tag, rule))
    return found


def resolve(
    role: str,
    current: Any,
    tags: Sequence[str],
    read: Callable[[str], Any | None],
    *,
    broken: Mapping[str, str],
) -> Baseline:
    """Args:
    role: the role id.
    current: its ``meta/services.yml`` at ``HEAD``.
    tags: release tags, in any order; anything not ``vX.Y.Z`` is skipped.
    read: the role's ``meta/services.yml`` in a tag, ``None`` when the tag
        does not carry it.
    broken: reason per release tag whose own deploy of *role* is known to
        fail (:func:`utils.github.variant.markers.broken_baselines`); such a
        tag is no candidate, so the next eligible tag takes its place.
    """
    pending = {
        path: dep
        for path, dep in dependencies(current).items()
        if major(dep.version) is not None
    }
    picks: dict[str, Selection] = {}
    fallbacks: dict[str, Selection] = {}
    walked: dict[str, dict[str, Dependency]] = {}
    skipped: list[tuple[str, str]] = []
    releases = sorted((tag for tag in tags if RELEASE_TAG.match(tag)), key=tag_key)
    for tag in reversed(releases):
        if len(picks) == len(pending):
            break
        document = read(tag)
        if document is None:
            break
        before = dependencies(document)
        found = _candidates(tag, before, pending, picks)
        if found and tag in broken:
            skipped.append((tag, broken[tag]))
            continue
        walked[tag] = before
        for selection in found:
            target = picks if selection.rule == LOWER_MAJOR else fallbacks
            target[selection.dependency] = selection
    chosen = [picks.get(path) or fallbacks[path] for path in {**fallbacks, **picks}]
    if not chosen:
        return Baseline(role, "", (), tuple(skipped))
    origin_tag = min((selection.tag for selection in chosen), key=tag_key)
    at_origin = walked[origin_tag]
    selections = sorted(
        (
            selection._replace(
                origin=at_origin[selection.dependency].version
                if selection.dependency in at_origin
                and at_origin[selection.dependency].name == selection.name
                else ""
            )
            for selection in chosen
        ),
        key=lambda selection: (tag_key(selection.tag), selection.dependency),
    )
    return Baseline(role, origin_tag, tuple(selections), tuple(skipped))


def all_release_tags(root: Path = PROJECT_ROOT) -> tuple[str, ...]:
    """Returns:
    every ``vX.Y.Z`` tag of *root*.
    """
    listed = subprocess.run(
        ["git", "tag", "--list", "v*"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return tuple(tag for tag in listed if RELEASE_TAG.match(tag))


def release_tags(root: Path = PROJECT_ROOT) -> tuple[str, ...]:
    """Returns:
    the release tags of *root* from :data:`BASELINE_FLOOR` on.
    """
    floor = tag_key(BASELINE_FLOOR)
    return tuple(tag for tag in all_release_tags(root) if tag_key(tag) >= floor)


def services_in_tags(
    role: str, tags: Sequence[str], root: Path = PROJECT_ROOT
) -> dict[str, Any | None]:
    """Returns:
    the parsed ``meta/services.yml`` per tag, ``None`` where the tag does not
    carry it.
    """
    return documents_in_tags(f"roles/{role}/{ROLE_FILE_META_SERVICES}", tags, root)


def documents_in_tags(
    path: str, tags: Sequence[str], root: Path = PROJECT_ROOT
) -> dict[str, Any | None]:
    """Returns:
    the parsed YAML file *path* per tag, ``None`` where the tag does not
    carry it.
    """
    request = "".join(f"{tag}:{path}\n" for tag in tags).encode()
    output = subprocess.run(
        ["git", "cat-file", "--batch"],
        cwd=root,
        input=request,
        capture_output=True,
        check=True,
    ).stdout
    documents: dict[str, Any | None] = {}
    offset = 0
    for tag in tags:
        end = output.index(b"\n", offset)
        header = output[offset:end].split()
        offset = end + 1
        if len(header) != 3 or header[1] != b"blob":
            documents[tag] = None
            continue
        size = int(header[2])
        documents[tag] = load_yaml_str(output[offset : offset + size].decode()) or {}
        offset += size + 1
    return documents


def tags_carrying(
    path: str, tags: Sequence[str], root: Path = PROJECT_ROOT
) -> tuple[str, ...]:
    """Returns:
    the tags of *tags* whose tree holds the file *path*, in their order.
    """
    request = "".join(f"{tag}:{path}\n" for tag in tags).encode()
    lines = (
        subprocess.run(
            ["git", "cat-file", "--batch-check"],
            cwd=root,
            input=request,
            capture_output=True,
            check=True,
        )
        .stdout.decode()
        .splitlines()
    )
    return tuple(
        tag
        for tag, line in zip(tags, lines, strict=True)
        if line.split()[1:2] == ["blob"]
    )


@functools.cache
def mode_tags(mode: str, root: Path = PROJECT_ROOT) -> tuple[str, ...]:
    """Returns:
    the release tags whose own tooling can run *mode*'s migration pass 1:
    those carrying its :data:`PASS_ONE_ENTRIES` entry, none for kubernetes,
    whose lab has no upgrade pass.
    """
    if mode == KUBERNETES:
        return ()
    return tags_carrying(PASS_ONE_ENTRIES[mode], release_tags(root), root)


@functools.cache
def architecture_tags(architecture: str, root: Path = PROJECT_ROOT) -> tuple[str, ...]:
    """Returns:
    the release tags whose own CI deployed on *architecture*: those carrying
    its :data:`ARCHITECTURE_ENTRIES` entry; every release tag for an
    architecture without an entry.
    """
    tags = release_tags(root)
    entry = ARCHITECTURE_ENTRIES.get(architecture)
    return tags if entry is None else tags_carrying(entry, tags, root)


def variant_count(document: Any) -> int:
    """Args:
    document: a parsed ``meta/variants.yml``, ``None`` when absent.

    Returns:
        the number of variants it declares; a role without a variant list
        has one.
    """
    return len(document) if isinstance(document, list) and document else 1


@functools.cache
def variant_tags(role: str, index: int, root: Path = PROJECT_ROOT) -> tuple[str, ...]:
    """Returns:
    the release tags in which *role* declares the variant at position
    *index*.
    """
    tags = release_tags(root)
    documents = documents_in_tags(f"roles/{role}/{ROLE_FILE_META_VARIANTS}", tags, root)
    return tuple(tag for tag in tags if index < variant_count(documents[tag]))


@functools.cache
def baseline_in(role: str, tags: tuple[str, ...]) -> Baseline:
    current = load_yaml_any(
        PROJECT_ROOT / "roles" / role / ROLE_FILE_META_SERVICES, default_if_missing={}
    )
    if not any(
        major(dep.version) is not None for dep in dependencies(current).values()
    ):
        return Baseline(role, "", ())
    documents = services_in_tags(role, tags)
    return resolve(role, current, tags, documents.get, broken=broken_baselines(role))


def candidate_tags(
    role: str, mode: str, architecture: str | None = None, variant: str = ""
) -> tuple[str, ...]:
    """Args:
    role: the role id.
    mode: the deploy mode of the migration row; only a release tag whose
        tooling can deploy that mode (:func:`mode_tags`) is a candidate.
    architecture: the row's CPU architecture; only a release tag whose CI
        deployed on it (:func:`architecture_tags`) is a candidate. ``None``
        takes every architecture's.
    variant: the row's comma-separated variant indices; only a release tag
        in which the role declares each of them (:func:`variant_tags`) is a
        candidate. Empty takes every tag.
    """
    tags = mode_tags(mode)
    if architecture is not None:
        proven = set(architecture_tags(architecture))
        tags = tuple(tag for tag in tags if tag in proven)
    indices = [int(part) for part in variant.split(",") if part]
    if indices:
        declared = set(variant_tags(role, max(indices)))
        tags = tuple(tag for tag in tags if tag in declared)
    return tags


def baseline_of(
    role: str, mode: str, architecture: str | None = None, variant: str = ""
) -> Baseline:
    """Args:
    role, mode, architecture, variant: see :func:`candidate_tags`.
    """
    return baseline_in(role, candidate_tags(role, mode, architecture, variant))


def versions(baseline: Baseline) -> str:
    """Returns:
    ``name=origin>current`` per migrated dependency, comma-joined: the
    compact form a matrix entry carries next to its ``baseline``.
    """
    return _VERSIONS_SEPARATOR.join(
        f"{selection.name}{_NAME_SEPARATOR}{selection.origin}"
        f"{_PAIR_SEPARATOR}{selection.current}"
        for selection in baseline.selections
    )


def parse_versions(text: str) -> list[tuple[str, str, str]]:
    """Args:
        text: what :func:`versions` wrote.

    Returns:
        ``(name, origin, current)`` per migrated dependency.
    """
    parsed = []
    for item in filter(None, text.split(_VERSIONS_SEPARATOR)):
        name, _, pair = item.rpartition(_NAME_SEPARATOR)
        origin, _, current = pair.partition(_PAIR_SEPARATOR)
        parsed.append((name, origin, current))
    return parsed


def render(baseline: Baseline) -> str:
    skipped = [f"  skipped {tag}: {reason}" for tag, reason in baseline.skipped]
    if not baseline.tag:
        if not skipped:
            return f"{baseline.role}: no baseline"
        header = f"{baseline.role}: no baseline left, every candidate is broken"
        return "\n".join([header, *skipped])
    lines = [f"{baseline.role}: baseline {baseline.tag}", *skipped]
    lines += [
        f"  {selection.dependency} ({selection.name}): "
        f"{selection.origin or 'absent'} in {baseline.tag} -> "
        f"{selection.current} at HEAD; candidate {selection.tag} "
        + (
            f"(newest with a lower major, {selection.baseline})"
            if selection.rule == LOWER_MAJOR
            else f"(oldest with a lower {selection.baseline} of the same major)"
        )
        for selection in baseline.selections
    ]
    return "\n".join(lines)
