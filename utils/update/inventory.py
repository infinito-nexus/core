from __future__ import annotations

import functools
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from utils.cache.files import read_text
from utils.docker.image.discovery import iter_compose_images, iter_role_images
from utils.docker.image.pin import REF, pin_class
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.update import source
from utils.update.base import declares_source, is_semver
from utils.update.docker import (
    _entry_image,
    compose_files,
    fetch_image_tags,
    sourced_services,
)
from utils.update.docker.compose import _compose_image_lines
from utils.update.docker.selection import version_lines
from utils.update.ref_pins import iter_declaration_files, located_refs, ref_moves
from utils.update.repository import (
    git_ls_remote_tags,
    is_commit_sha,
    latest_release,
    release_contains,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

REPOSITORY = "repository"
IMAGE = "image"
COMPOSE = "compose"
SOURCE = "source"
KINDS = (REPOSITORY, IMAGE, COMPOSE, SOURCE)


@dataclass(frozen=True)
class Pin:
    """
    Args:
        kind: one of ``KINDS``.
        path: file that carries the pin.
        line: 1-indexed line of the pin.
        value: the pinned value.
        moving: whether the value names something its upstream moves under
            it: no semver, a branch, or an image tag that is neither a
            version nor a digest.
        tags: lists the versions the pin's upstream publishes, for a commit
            only a release that contains it; it reads the network.
    """

    kind: str
    path: Path
    line: int
    value: str
    moving: bool
    tags: Callable[[], list[str]] = field(compare=False)


def _is_template(value: str) -> bool:
    stripped = value.strip()
    return stripped.startswith("{{") and stripped.endswith("}}")


def releases_containing(url: str, sha: str) -> list[str]:
    """Args:
        url: the upstream repository.
        sha: the pinned commit.

    Returns:
        The upstream's newest release when it contains *sha*, else nothing,
        so a commit ahead of every release has no release to move to.
    """
    newest = latest_release(git_ls_remote_tags(url))
    return [newest] if newest and release_contains(url, sha, newest) else []


def repository_pins(repo_root: Path) -> list[Pin]:
    """Args:
        repo_root: repository root holding ``roles/``.

    Returns:
        Every ``(repository, ref)`` pin of a maintained role, a ref that only
        renders another key and one that declares its own ``update:`` source
        left out.
    """
    pins: list[Pin] = []
    for _role, config_path, prefix in iter_declaration_files(repo_root):
        for ref in located_refs(config_path, prefix):
            if _is_template(ref.ref) or declares_source(ref.entity, "ref"):
                continue
            tags = (
                functools.partial(releases_containing, ref.repository, ref.ref)
                if is_commit_sha(ref.ref)
                else functools.partial(git_ls_remote_tags, ref.repository)
            )
            pins.append(
                Pin(
                    kind=REPOSITORY,
                    path=config_path,
                    line=ref.line,
                    value=ref.ref,
                    moving=ref_moves(ref.ref, ref.entity),
                    tags=tags,
                )
            )
    return pins


def image_pins(repo_root: Path) -> list[Pin]:
    """Args:
        repo_root: repository root holding ``roles/``.

    Returns:
        The ``version`` of every image a maintained role pins in its
        ``meta/services.yml``, a version that declares its own ``update:``
        source left out.
    """
    pins: list[Pin] = []
    for ref in iter_role_images(repo_root):
        if ref.derived or ref.source_file != ROLE_FILE_META_SERVICES:
            continue
        config_path = repo_root / "roles" / ref.role / ROLE_FILE_META_SERVICES
        line = version_lines(read_text(str(config_path)).splitlines()).get(ref.service)
        if line is None or ref.service in sourced_services(config_path):
            continue
        pins.append(
            Pin(
                kind=IMAGE,
                path=config_path,
                line=line,
                value=ref.version,
                moving=pin_class(ref.version) == REF,
                tags=functools.partial(
                    fetch_image_tags, _entry_image(ref), ref.version
                ),
            )
        )
    return pins


def compose_pins(repo_root: Path, tracked: Iterable[str]) -> list[Pin]:
    """Args:
        repo_root: repository root the tracked paths are relative to.
        tracked: repository-relative paths of the tracked files.

    Returns:
        The tag of every ``image:`` literal of the compose files the compose
        updater owns.
    """
    pins: list[Pin] = []
    for ref in iter_compose_images(repo_root, compose_files(repo_root, tracked)):
        compose_path = repo_root / ref.source_file
        line = _compose_image_lines(read_text(str(compose_path))).get(ref.service)
        if line is None:
            continue
        pins.append(
            Pin(
                kind=COMPOSE,
                path=compose_path,
                line=line + 1,
                value=ref.version,
                moving=pin_class(ref.version) == REF,
                tags=functools.partial(
                    fetch_image_tags, _entry_image(ref), ref.version
                ),
            )
        )
    return pins


def source_pins(repo_root: Path) -> list[Pin]:
    """Args:
        repo_root: repository root holding ``roles/``.

    Returns:
        Every pin that names its upstream in an ``update:`` block. Its source
        writes the value, so a release number stays fixed even on a branch
        named after it and moves with the pins sharing that source, and so
        does the commit of a release.
    """
    return [
        Pin(
            kind=SOURCE,
            path=entry.config_path,
            line=entry.line,
            value=entry.current,
            moving=not is_semver(entry.current)
            and entry.source.get("type") != source.RELEASE_COMMIT,
            tags=functools.partial(source.candidates, entry, repo_root),
        )
        for entry in source.collect_entries(repo_root)
    ]


def iter_pins(repo_root: Path, tracked: Iterable[str]) -> list[Pin]:
    """Args:
        repo_root: repository root.
        tracked: repository-relative paths of the tracked files.

    Returns:
        The pins of every kind in ``KINDS``.
    """
    return (
        repository_pins(repo_root)
        + image_pins(repo_root)
        + compose_pins(repo_root, tracked)
        + source_pins(repo_root)
    )
