from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from yaml import YAMLError

from cli.administration.roles.manifest import STATUSES
from cli.contributing.role.repository.pin import Core, parse_core
from cli.contributing.role.repository.render import (
    PIN_FILE,
    ROLES_DIR,
    repository_name,
)
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_MAIN

if TYPE_CHECKING:
    from pathlib import Path

VERIFIED = STATUSES[0]
_SLUG = re.compile(
    r"https://github\.com/(?P<slug>[A-Za-z0-9-]+/(?P<name>[A-Za-z0-9._-]+?))(?:\.git)?",
    re.ASCII,
)


@dataclass(frozen=True)
class Release:
    """
    Args:
        url: the https URL of the role repository.
        version: the release tag.
        commit: the 40-hex commit the tag resolves to.
        role: the one role under ``roles/`` at that commit.
        galaxy: ``galaxy_info`` of its ``meta/main.yml`` at that commit.
        core: the ``core`` pin of its ``infinito.yml`` at that commit.
    """

    url: str
    version: str
    commit: str
    role: str
    galaxy: dict[str, Any]
    core: Core


@dataclass(frozen=True)
class Verified:
    """
    Args:
        run: the https URL of the green verify run.
        at: the date the run is recorded, ``YYYY-MM-DD``.
        jobs_sha256: the sha256 of the run's ``job-list.json``.
    """

    run: str
    at: str
    jobs_sha256: str


def slug_of(url: str, role: str) -> str | None:
    """
    Args:
        url: the https URL of a role repository on GitHub.
        role: the role it holds.

    Returns:
        ``<owner>/<repo>`` when *url* names the ``i8-role-<entity>``
        repository of *role* on GitHub, else ``None``.
    """
    match = _SLUG.fullmatch(url)
    if match is None or match["name"] != repository_name(role):
        return None
    return match["slug"]


def build_entry(
    release: Release, maintainer: str, verified: Verified, bundled: bool
) -> dict[str, Any]:
    """
    Args:
        release: the role repository at its release tag.
        maintainer: the owner of the role repository.
        verified: the green verify run of that tag.
        bundled: whether every checkout pulls the role.

    Returns:
        The registry entry, in the field order of the registry.
    """
    return {
        "url": release.url,
        "version": release.version,
        "commit": release.commit,
        "path": f"{ROLES_DIR}/{release.role}",
        "description": release.galaxy.get("description"),
        "infinito": {"version": release.core.version, "commit": release.core.commit},
        "license": release.galaxy.get("license"),
        "maintainer": maintainer,
        "status": VERIFIED,
        "verified": {
            "run": verified.run,
            "at": verified.at,
            "jobs_sha256": verified.jobs_sha256,
        },
        "bundled": bundled,
    }


@dataclass(frozen=True)
class Tagged:
    """
    Args:
        url: the https URL of the role repository.
        version: the release tag.
        commit: the commit the tag resolves to.
        role: the role the repository holds.
    """

    url: str
    version: str
    commit: str
    role: str


def parse_release(
    tagged: Tagged, pin: str, meta: str
) -> tuple[Release | None, list[str]]:
    """
    Args:
        tagged: the role repository at its release tag.
        pin: the text of ``infinito.yml`` at the tag commit.
        meta: the text of the role's ``meta/main.yml`` at the tag commit.

    Returns:
        The release and no errors, or ``None`` and one line per error.
    """
    version = tagged.version
    errors: list[str] = []
    try:
        pinned = load_yaml_str(pin)
        galaxy = (load_yaml_str(meta) or {}).get("galaxy_info")
    except (YAMLError, AttributeError) as exc:
        return None, [
            f"{version}: {PIN_FILE} or {ROLE_FILE_META_MAIN} is no YAML mapping ({exc})"
        ]
    core = parse_core(pinned if isinstance(pinned, dict) else {}, errors)
    if not isinstance(galaxy, dict):
        errors.append(f"{ROLE_FILE_META_MAIN}: galaxy_info is missing at {version}")
    if errors:
        return None, [f"{version}: {error}" for error in errors]
    release = Release(tagged.url, version, tagged.commit, tagged.role, galaxy, core)
    return release, []


def _git(repository: Path, *args: str) -> str | None:
    result = subprocess.run(
        ["git", *args],
        cwd=repository,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    return result.stdout if result.returncode == 0 else None


def head_commit(repository: Path) -> str | None:
    """
    Args:
        repository: a git checkout.

    Returns:
        The commit its ``HEAD`` points at.
    """
    head = _git(repository, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    return head.strip() if head else None


def read_release(
    repository: Path, url: str, tag: str
) -> tuple[Release | None, list[str]]:
    """
    Args:
        repository: a git clone of the role repository holding *tag*.
        url: its https URL.
        tag: the release tag to read.

    Returns:
        The repository at *tag* and no errors, or ``None`` and one line per
        error naming the fix.
    """
    resolved = _git(
        repository, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}"
    )
    if not resolved:
        return None, [f"{tag}: no tag of {repository}; push the release tag first"]
    commit = resolved.strip()
    listed = _git(repository, "ls-tree", "--name-only", f"{commit}:{ROLES_DIR}")
    roles = (listed or "").split()
    if len(roles) != 1:
        return None, [
            f"{tag}: {ROLES_DIR}/ holds {roles}; an i8-role-* repository holds one role"
        ]
    role = roles[0]
    pin = _git(repository, "show", f"{commit}:{PIN_FILE}")
    meta = _git(
        repository, "show", f"{commit}:{ROLES_DIR}/{role}/{ROLE_FILE_META_MAIN}"
    )
    if pin is None or meta is None:
        return None, [
            f"{tag}: {PIN_FILE} or {ROLES_DIR}/{role}/{ROLE_FILE_META_MAIN} is missing"
        ]
    return parse_release(Tagged(url, tag, commit, role), pin, meta)
