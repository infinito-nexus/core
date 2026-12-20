"""Detect and rewrite outdated git `ref:` values in `roles/*/meta/services.yml`
and `roles/*/meta/addons/*.yml`.

Counterpart to :mod:`utils.update.docker` (which bumps OCI image
`version:` tags). Both share the semver primitives in
:mod:`utils.update.base`; this module owns the recursive walker over
the services map and the upstream lookups via ``git ls-remote``.

Recursive walker: every dict at any depth (top-level entity,
sub-entity, plugin map, an addon's ``config``, ...) that declares BOTH
`repository:` and `ref:` is a candidate. Two kinds of ref are tracked:

- a semver ref moves to the newest tag of the same depth and flavor,
  read with ``git ls-remote --tags <repository>``;
- a full 40-hex commit SHA moves to the newest release tag when that tag
  contains it, else to the tip of the repository's default branch, read
  with ``git ls-remote <repository> HEAD``; a pin never moves back to an
  older release. An entity declaring ``ref_kind: commit`` always follows
  the tip, since a release tag would break its commit refspec.

Branches (`master`, `main`, `stable`) and short SHAs are skipped.

Each unique repository URL is queried once per lookup kind and run; the
result is reused for every entry pointing at the same repo. A failed
lookup leaves the entry untouched.

Suppress a check by placing ``# nocheck: repository-version`` on the
line directly above the `ref:` key.

A `ref:` that names its own upstream in an ``update:`` block belongs to
:mod:`utils.update.source` and is not collected here.
"""

from __future__ import annotations

import concurrent.futures
import subprocess
import tempfile
from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.annotations.suppress import is_suppressed_at
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.digests import COMMIT
from utils.git_refspec import REF_COMMIT_KEY, REF_KIND_KEY
from utils.roles.mapping import ROLE_DIR_META_ADDONS, ROLE_FILE_META_SERVICES
from utils.update.base import (
    declares_source,
    is_maintained,
    is_semver,
    latest_semver,
    resolve_max_fetch_workers,
    version_depth,
    version_flavor,
    version_key,
)
from utils.update.repository.ref_commit import (
    REF_KEY,
    bind_commits,
    claim_line,
    declaration_lines,
    line_index,
    update_config_refs,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from concurrent.futures import Executor
    from pathlib import Path

_NOCHECK_MARKER = "repository-version"

_FETCH_TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class RepositoryRefEntry:
    role: str
    entity_path: tuple[str, ...]
    repository: str
    ref: str
    config_path: Path
    line: int
    tracks_tip: bool = False
    commit_line: int | None = None


@dataclass(frozen=True)
class RepositoryRefUpdate:
    entry: RepositoryRefEntry
    latest: str
    commit: str | None = None


def _walk(
    node, path: tuple[str, ...]
) -> Iterator[tuple[tuple[str, ...], str, str, dict]]:
    """Yield ``(entity_path, repository, ref, entity)`` for every dict in
    the tree that declares both keys with truthy string values."""
    if isinstance(node, dict):
        repo = node.get("repository")
        ref = node.get("ref")
        if isinstance(repo, str) and repo and isinstance(ref, str) and ref:
            yield (path, repo.strip(), ref.strip(), node)
        for key, value in node.items():
            if key in ("repository", "ref"):
                continue
            yield from _walk(value, (*path, str(key)))
    elif isinstance(node, list):
        for index, item in enumerate(node):
            yield from _walk(item, (*path, f"[{index}]"))


def walk_repo_ref_pairs(
    node, path: tuple[str, ...]
) -> Iterator[tuple[tuple[str, ...], str, str]]:
    """Yield ``(entity_path, repository, ref)`` for every dict in the
    tree that declares both keys with truthy string values."""
    for entity_path, repo, ref, _entity in _walk(node, path):
        yield (entity_path, repo, ref)


def is_commit_sha(value: str) -> bool:
    """Report whether *value* is a full 40-hex commit SHA.

    Args:
        value: a `ref:` value.
    """
    return COMMIT.fullmatch(value) is not None


def _ls_remote(*args: str) -> str | None:
    """Return the stdout of ``git ls-remote``, or ``None`` when git is
    missing, times out or exits non-zero.

    Args:
        args: arguments after ``git ls-remote``.
    """
    try:
        proc = subprocess.run(
            ["git", "ls-remote", *args],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def latest_release(tags: list[str]) -> str | None:
    """Return the newest unflavored semver tag, so ``-rc.1`` never wins.

    Args:
        tags: tag names of one repository.
    """
    return max(
        (tag for tag in tags if is_semver(tag) and not version_flavor(tag)),
        key=version_key,
        default=None,
    )


def _git_succeeds(git_dir: str, *args: str) -> bool:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=git_dir,
            capture_output=True,
            text=True,
            timeout=_FETCH_TIMEOUT_SECONDS,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def release_contains(url: str, sha: str, tag: str) -> bool:
    """Report whether release *tag* of *url* contains commit *sha*, so a pin
    never moves back to a release older than itself.

    Args:
        url: the upstream repository.
        sha: the pinned commit.
        tag: the release tag the pin would move to.

    Returns:
        ``True`` only when a treeless fetch of the tag proves *sha* its
        ancestor; a failed fetch proves nothing and yields ``False``.
    """
    ref = f"refs/tags/{tag}"
    with tempfile.TemporaryDirectory() as git_dir:
        return (
            _git_succeeds(git_dir, "init", "--bare", "--quiet")
            and _git_succeeds(
                git_dir,
                "fetch",
                "--quiet",
                "--no-tags",
                "--filter=tree:0",
                url,
                f"{ref}:{ref}",
            )
            and _git_succeeds(git_dir, "merge-base", "--is-ancestor", sha, ref)
        )


def git_ls_remote_head(url: str) -> str | None:
    """Return the commit the remote's ``HEAD`` (its default branch) points
    at, or ``None`` when the lookup fails."""
    stdout = _ls_remote(url, "HEAD")
    for line in (stdout or "").splitlines():
        sha, _, name = line.partition("\t")
        if name == "HEAD" and is_commit_sha(sha):
            return sha
    return None


def git_ls_remote_tags(url: str) -> list[str]:
    """Return tag names from ``git ls-remote --tags``, stripped of the
    ``refs/tags/`` prefix and the ``^{}`` peeled-tag marker."""
    return sorted(git_ls_remote_tag_commits(url))


def git_ls_remote_tag_commits(url: str) -> dict[str, str]:
    """Args:
        url: the repository ``git ls-remote --tags`` reads.

    Returns:
        ``{tag: object}`` without the ``refs/tags/`` prefix, where an
        annotated tag maps to the commit its ``^{}`` line peels it to;
        empty when the lookup fails.
    """
    stdout = _ls_remote("--tags", url)
    if stdout is None:
        return {}
    direct: dict[str, str] = {}
    peeled: dict[str, str] = {}
    for line in stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 2 or not parts[1].startswith("refs/tags/"):
            continue
        name = parts[1][len("refs/tags/") :]
        target = peeled if name.endswith("^{}") else direct
        name = name.removesuffix("^{}")
        if name:
            target[name] = parts[0]
    return {**direct, **peeled}


def git_ref_resolves(url: str, ref: str) -> bool | None:
    """
    Args:
        url: repository to query.
        ref: branch or tag name a pin would check out.

    Returns:
        Whether ``git ls-remote`` lists ``refs/heads/<ref>`` or
        ``refs/tags/<ref>``, ``None`` when the lookup fails.
    """
    wanted = (f"refs/heads/{ref}", f"refs/tags/{ref}")
    stdout = _ls_remote(url, *wanted)
    if stdout is None:
        return None
    return any(
        line.partition("\t")[2].removesuffix("^{}") in wanted
        for line in stdout.splitlines()
    )


def suppressed_ref_lines(config_path: Path) -> set[int]:
    """Return 1-indexed line numbers of `ref:` declarations that carry
    a ``# nocheck: repository-version`` marker on the preceding line."""
    raw = read_text(str(config_path))
    lines = raw.splitlines()
    suppressed: set[int] = set()
    for line_no, _ref_value in declaration_lines(lines, REF_KEY):
        if is_suppressed_at(lines, line_no, _NOCHECK_MARKER):
            suppressed.add(line_no)
    return suppressed


def _entries_of_file(
    role_name: str, config_path: Path, entity_prefix: tuple[str, ...]
) -> list[RepositoryRefEntry]:
    """Return the unsuppressed semver and commit-SHA ``(repository, ref)``
    entries of one declaration file.

    Args:
        role_name: role the file belongs to, carried into each entry.
        config_path: YAML file to read.
        entity_prefix: path segments prepended to the entity path, so an
            addon's entries stay distinguishable from a service's.
    """
    data = load_yaml_any(str(config_path), default_if_missing=None)
    if not isinstance(data, dict):
        return []

    lines = read_text(str(config_path)).splitlines()
    ref_lines = line_index(lines, REF_KEY)
    commit_lines = line_index(lines, REF_COMMIT_KEY)

    suppressed = suppressed_ref_lines(config_path)
    entries: list[RepositoryRefEntry] = []
    for entity_path, repo, ref, entity in _walk(data, entity_prefix):
        if not (is_commit_sha(ref) or is_semver(ref)):
            continue
        line_no = claim_line(ref_lines, ref)
        if line_no is None:
            continue
        commit_line = claim_line(commit_lines, entity.get(REF_COMMIT_KEY))
        if line_no in suppressed or declares_source(entity, REF_KEY):
            continue
        entries.append(
            RepositoryRefEntry(
                role=role_name,
                entity_path=entity_path,
                repository=repo,
                ref=ref,
                config_path=config_path,
                line=line_no,
                tracks_tip=entity.get(REF_KIND_KEY) == "commit",
                commit_line=commit_line,
            )
        )
    return entries


def collect_entries(repo_root: Path) -> list[RepositoryRefEntry]:
    """Return every semver or commit-SHA ``(repository, ref)`` declaration
    under ``roles/*/meta/services.yml`` and ``roles/*/meta/addons/*.yml``
    whose ref is not suppressed."""
    roles_root = repo_root / "roles"
    entries: list[RepositoryRefEntry] = []
    for role_dir in sorted(p for p in roles_root.iterdir() if p.is_dir()):
        if not is_maintained(roles_root, role_dir.name):
            continue
        services_path = role_dir / ROLE_FILE_META_SERVICES
        if services_path.is_file():
            entries += _entries_of_file(role_dir.name, services_path, ())

        addons_dir = role_dir / ROLE_DIR_META_ADDONS
        if not addons_dir.is_dir():
            continue
        for addon_path in sorted(addons_dir.glob("*.yml")):
            entries += _entries_of_file(
                role_dir.name, addon_path, ("addons", addon_path.stem)
            )
    return entries


def _target_ref(
    entry: RepositoryRefEntry,
    repo_tags: dict[str, list[str]],
    repo_heads: dict[str, str | None],
    released: dict[tuple[str, str], str],
) -> str | None:
    """Return the ref *entry* should move to, or ``None`` when it stays.

    Args:
        entry: a collected declaration.
        repo_tags: tag names per repository, empty when the lookup failed.
        repo_heads: default-branch tip per repository, ``None`` when the
            lookup failed.
        released: the newest release tag per ``(repository, sha)`` pin that
            the tag contains.
    """
    if is_commit_sha(entry.ref):
        release = (
            None if entry.tracks_tip else released.get((entry.repository, entry.ref))
        )
        if release:
            return release
        tip = repo_heads.get(entry.repository)
        return tip if tip and tip != entry.ref else None
    tags = repo_tags.get(entry.repository, [])
    if not tags:
        return None
    latest = latest_semver(
        tags,
        version_depth(entry.ref),
        version_flavor(entry.ref),
    )
    if latest and version_key(entry.ref) < version_key(latest):
        return latest
    return None


def _released_pins(
    entries: list[RepositoryRefEntry],
    repo_tags: dict[str, list[str]],
    pool: Executor,
) -> dict[tuple[str, str], str]:
    candidates = sorted(
        {
            (e.repository, e.ref, release)
            for e in entries
            if is_commit_sha(e.ref)
            and not e.tracks_tip
            and (release := latest_release(repo_tags[e.repository]))
        }
    )
    contained = pool.map(lambda c: release_contains(*c), candidates)
    return {
        (repo, sha): tag
        for (repo, sha, tag), ok in zip(candidates, contained, strict=True)
        if ok
    }


def _sha_heads(
    entries: list[RepositoryRefEntry],
    released: dict[tuple[str, str], str],
    pool: Executor,
) -> dict[str, str | None]:
    sha_repos = sorted(
        {
            e.repository
            for e in entries
            if is_commit_sha(e.ref)
            and (e.tracks_tip or (e.repository, e.ref) not in released)
        }
    )
    heads = pool.map(git_ls_remote_head, sha_repos)
    return dict(zip(sha_repos, heads, strict=True))


def find_outdated_updates(repo_root: Path) -> list[RepositoryRefUpdate]:
    """Cross-reference every collected entry against its upstream and
    return the entries that are behind: a semver ref older than the latest
    tag with the same depth and flavor (``git ls-remote --tags``), a commit
    SHA contained in its upstream's newest release tag
    (:func:`release_contains`), or any other commit SHA that is not the
    default branch's tip (``git ls-remote <repository> HEAD``)."""
    entries = collect_entries(repo_root)
    repos = sorted({e.repository for e in entries})
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=resolve_max_fetch_workers()
    ) as pool:
        tags = pool.map(git_ls_remote_tags, repos)
        repo_tags: dict[str, list[str]] = dict(zip(repos, tags, strict=True))
        released = _released_pins(entries, repo_tags, pool)
        repo_heads = _sha_heads(entries, released, pool)
        targets = [
            (entry, target)
            for entry in entries
            if (target := _target_ref(entry, repo_tags, repo_heads, released))
        ]
        moves = bind_commits(targets, git_ls_remote_tag_commits, pool)
    return [
        RepositoryRefUpdate(entry=entry, latest=target, commit=commit)
        for entry, target, commit in moves
    ]


def apply_updates(updates: list[RepositoryRefUpdate]) -> list[Path]:
    """Apply every update in *updates* to disk. Returns the list of
    config files that were actually modified."""
    grouped: dict[Path, dict[int, str]] = {}
    for update in updates:
        lines = grouped.setdefault(update.entry.config_path, {})
        lines[update.entry.line] = update.latest
        if update.commit and update.entry.commit_line:
            lines[update.entry.commit_line] = update.commit

    changed_paths: list[Path] = []
    for config_path, line_to_new_ref in sorted(grouped.items()):
        if update_config_refs(config_path, line_to_new_ref):
            changed_paths.append(config_path)
    return changed_paths
