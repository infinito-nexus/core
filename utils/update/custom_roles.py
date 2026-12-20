from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.cache.yaml import load_yaml_any
from utils.digests import COMMIT
from utils.roles.custom import (
    MANIFEST_COMMIT_KEY,
    MANIFEST_FILE,
    RELEASE_TAG,
    is_custom,
)
from utils.update.base import version_key
from utils.update.repository import git_ls_remote_tag_commits

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True)
class CustomRolePin:
    """
    Args:
        group: the custom role the manifest pins.
        url: its repository.
        version: the pinned tag.
        commit: the commit the pinned tag resolves to.
    """

    group: str
    url: str
    version: str
    commit: str


@dataclass(frozen=True)
class CustomRolePinUpdate:
    """
    Args:
        pin: the pin as the manifest holds it.
        version: the newest release tag of the repository.
        commit: the commit that tag resolves to.
    """

    pin: CustomRolePin
    version: str
    commit: str


def collect_pins(repo_root: Path) -> list[CustomRolePin]:
    """
    Args:
        repo_root: repository root holding the manifest.

    Returns:
        Every deprecated ``web-app-cst-*`` entry whose ``version`` is a
        release tag ``vX.Y.Z`` or ``X.Y.Z`` and whose ``commit`` is a full
        commit SHA; an official entry moves only with a green verify run,
        through :mod:`cli.contributing.role.official.registry`.
    """
    data = load_yaml_any(str(repo_root / MANIFEST_FILE), default_if_missing={})
    entries = data.items() if isinstance(data, dict) else ()
    deprecated = [(group, entry) for group, entry in entries if is_custom(str(group))]
    pins = (
        _pin(str(group), entry)
        for group, entry in sorted(deprecated, key=lambda item: str(item[0]))
    )
    return [pin for pin in pins if pin is not None]


def _is_text(value: object, pattern: re.Pattern[str] | None) -> bool:
    return isinstance(value, str) and (
        pattern is None or bool(pattern.fullmatch(value))
    )


def _pin(group: str, entry: object) -> CustomRolePin | None:
    if not isinstance(entry, dict):
        return None
    url, version, commit = (
        entry.get(key) for key in ("url", "version", MANIFEST_COMMIT_KEY)
    )
    if (
        _is_text(url, None)
        and _is_text(version, RELEASE_TAG)
        and _is_text(commit, COMMIT)
    ):
        return CustomRolePin(group, url, version, commit)
    return None


def newest_release(
    pin: CustomRolePin, commits: dict[str, str]
) -> CustomRolePinUpdate | None:
    """
    Args:
        pin: the pin as the manifest holds it.
        commits: every tag of its repository with the commit it peels to.

    Returns:
        The newest release tag above the pin with its commit, or ``None``.
    """
    newest = max(filter(RELEASE_TAG.fullmatch, commits), key=version_key, default=None)
    if newest is None or version_key(newest) <= version_key(pin.version):
        return None
    commit = commits[newest]
    if not COMMIT.fullmatch(commit):
        return None
    return CustomRolePinUpdate(pin=pin, version=newest, commit=commit)


def find_outdated_updates(repo_root: Path) -> list[CustomRolePinUpdate]:
    """Args:
        repo_root: repository root holding the manifest.

    Returns:
        One update per pin whose repository carries a newer release tag
        ``vX.Y.Z`` or ``X.Y.Z``, with the commit the tag peels to; a moving
        tag such as ``latest`` and a prerelease are never picked.
    """
    return [
        update
        for update in (
            newest_release(pin, git_ls_remote_tag_commits(pin.url))
            for pin in collect_pins(repo_root)
        )
        if update is not None
    ]


def entry_block(group: str) -> re.Pattern[str]:
    """
    Args:
        group: a role the manifest lists.

    Returns:
        The pattern of its top-level block, from ``<group>:`` through its
        last indented or blank line.
    """
    return re.compile(
        rf"(?m)^{re.escape(group)}:[ \t]*\n(?:[ \t]+.*(?:\n|\Z)|[ \t]*\n)*"
    )


def _rewrite(text: str, update: CustomRolePinUpdate) -> str:
    match = entry_block(update.pin.group).search(text)
    if match is None:
        return text
    body = match.group(0)
    indent = re.search(r"(?m)^[ \t]+(?=\S)", body)
    if indent is None:
        return text
    for key, old, new in (
        ("version", update.pin.version, update.version),
        (MANIFEST_COMMIT_KEY, update.pin.commit, update.commit),
    ):
        body = re.sub(
            rf"(?m)^({re.escape(indent[0])}{key}:[ \t]*)([\"']?){re.escape(old)}\2([ \t]*(?:#.*)?)$",
            lambda found, value=new: f"{found[1]}{found[2]}{value}{found[2]}{found[3]}",
            body,
        )
    return f"{text[: match.start()]}{body}{text[match.end() :]}"


def apply_updates(repo_root: Path, updates: list[CustomRolePinUpdate]) -> list[Path]:
    """Args:
        repo_root: repository root holding the manifest.
        updates: the bumps :func:`find_outdated_updates` returned.

    Returns:
        The manifest when it changed, else nothing.
    """
    path = repo_root / MANIFEST_FILE
    if not updates:
        return []
    text = path.read_text(  # nocheck: cache-read -- rewritten below, a cached copy would go stale
        encoding="utf-8"
    )
    rewritten = text
    for update in updates:
        rewritten = _rewrite(rewritten, update)
    if rewritten == text:
        return []
    path.write_text(rewritten, encoding="utf-8")
    return [path]
