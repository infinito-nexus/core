from __future__ import annotations

import functools
import re
import subprocess
from typing import TYPE_CHECKING, NamedTuple

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path
    from typing import Any

RELEASE_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")

# At most three digits, so a date version such as 2026.11 reads as no major.
_MAJOR = re.compile(r"^v?(\d{1,3})(?=[.\-_+]|$)")

DEPENDENCY_FIELDS = (("image", "version"), ("repository", "ref"))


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
    tag: the newest release tag carrying a lower major.
    """

    dependency: str
    name: str
    baseline: str
    current: str
    tag: str


class Baseline(NamedTuple):
    """Attributes:
    role: the role id.
    tag: the oldest candidate tag, empty when the role has none.
    selections: every dependency that found a candidate, oldest tag first.
    """

    role: str
    tag: str
    selections: tuple[Selection, ...]


def major(version: Any) -> int | None:
    match = _MAJOR.match(str(version).strip())
    return int(match.group(1)) if match else None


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


def _tag_key(tag: str) -> tuple[int, int, int]:
    match = RELEASE_TAG.match(tag)
    if match is None:
        raise ValueError(f"not a release tag: {tag!r}")
    first, second, third = match.groups()
    return int(first), int(second), int(third)


def resolve(
    role: str,
    current: Any,
    tags: Sequence[str],
    read: Callable[[str], Any | None],
) -> Baseline:
    """Args:
    role: the role id.
    current: its ``meta/services.yml`` at ``HEAD``.
    tags: release tags, in any order; anything not ``vX.Y.Z`` is skipped.
    read: the role's ``meta/services.yml`` in a tag, ``None`` when the tag
        does not carry it.
    """
    pending = {
        path: dep
        for path, dep in dependencies(current).items()
        if major(dep.version) is not None
    }
    selections: list[Selection] = []
    releases = sorted((tag for tag in tags if RELEASE_TAG.match(tag)), key=_tag_key)
    for tag in reversed(releases):
        if not pending:
            break
        document = read(tag)
        if document is None:
            break
        before = dependencies(document)
        for path, dep in list(pending.items()):
            old = before.get(path)
            if old is None or old.name != dep.name:
                continue
            old_major = major(old.version)
            if old_major is not None and old_major < (major(dep.version) or 0):
                selections.append(
                    Selection(path, dep.name, old.version, dep.version, tag)
                )
                del pending[path]
    selections.sort(
        key=lambda selection: (_tag_key(selection.tag), selection.dependency)
    )
    return Baseline(role, selections[0].tag if selections else "", tuple(selections))


def release_tags(root: Path = PROJECT_ROOT) -> tuple[str, ...]:
    listed = subprocess.run(
        ["git", "tag", "--list", "v*"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return tuple(tag for tag in listed if RELEASE_TAG.match(tag))


def services_in_tags(
    role: str, tags: Sequence[str], root: Path = PROJECT_ROOT
) -> dict[str, Any | None]:
    """Returns:
    the parsed ``meta/services.yml`` per tag, ``None`` where the tag does not
    carry it.
    """
    path = f"roles/{role}/{ROLE_FILE_META_SERVICES}"
    request = "".join(f"{tag}:{path}\n" for tag in tags).encode()
    # cat-file --batch instead of one `git show` per tag: a full sweep reads
    # every row's role against every release.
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


@functools.cache
def baseline_of(role: str) -> Baseline:
    current = load_yaml_any(
        PROJECT_ROOT / "roles" / role / ROLE_FILE_META_SERVICES, default_if_missing={}
    )
    if not any(
        major(dep.version) is not None for dep in dependencies(current).values()
    ):
        return Baseline(role, "", ())
    tags = release_tags()
    documents = services_in_tags(role, tags)
    return resolve(role, current, tags, documents.get)


def baseline_tag(role: str) -> str:
    return baseline_of(role).tag


def render(baseline: Baseline) -> str:
    if not baseline.tag:
        return f"{baseline.role}: no baseline"
    lines = [f"{baseline.role}: baseline {baseline.tag}"]
    lines += [
        f"  {selection.dependency} ({selection.name}): {selection.baseline} "
        f"in {selection.tag} -> {selection.current} at HEAD"
        for selection in baseline.selections
    ]
    return "\n".join(lines)
