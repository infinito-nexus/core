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
line directly above the `ref:` key. A ref declared ``# nocheck: rolling``
moves only in the rolling run, see :mod:`utils.update.rolling`.

A `ref:` that names its own upstream in an ``update:`` block belongs to
:mod:`utils.update.source` and is not collected here.
"""

from __future__ import annotations

import concurrent.futures
import re
import subprocess
import tempfile
from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.digests import COMMIT
from utils.git_refspec import REF_KIND_KEY
from utils.update import rolling
from utils.update.base import (
    declares_source,
    is_semver,
    latest_semver,
    resolve_max_fetch_workers,
    version_depth,
    version_flavor,
    version_key,
)
from utils.update.ref_pins import (
    iter_declaration_files,
    located_refs,
    suppressed_ref_lines,
)

if TYPE_CHECKING:
    from pathlib import Path

_FETCH_TIMEOUT_SECONDS = 120

_REF_VALUE_RE = re.compile(
    r"^(?P<prefix>\s*ref\s*:\s*)"
    r"(?P<quote>[\"']?)(?P<value>[^\"'#\s]+)(?P=quote)"
    r"(?P<suffix>\s*(?:#.*)?)$"
)


@dataclass(frozen=True)
class RepositoryRefEntry:
    role: str
    entity_path: tuple[str, ...]
    repository: str
    ref: str
    config_path: Path
    line: int
    tracks_tip: bool = False


@dataclass(frozen=True)
class RepositoryRefUpdate:
    entry: RepositoryRefEntry
    latest: str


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
    suppressed = suppressed_ref_lines(config_path)
    entries: list[RepositoryRefEntry] = []
    for pin in located_refs(config_path, entity_prefix):
        if not (is_commit_sha(pin.ref) or is_semver(pin.ref)):
            continue
        if pin.line in suppressed or declares_source(pin.entity, "ref"):
            continue
        entries.append(
            RepositoryRefEntry(
                role=role_name,
                entity_path=pin.entity_path,
                repository=pin.repository,
                ref=pin.ref,
                config_path=config_path,
                line=pin.line,
                tracks_tip=pin.entity.get(REF_KIND_KEY) == "commit",
            )
        )
    return entries


def collect_entries(repo_root: Path) -> list[RepositoryRefEntry]:
    """Return every semver or commit-SHA ``(repository, ref)`` declaration
    under ``roles/*/meta/services.yml`` and ``roles/*/meta/addons/*.yml``
    whose ref is not suppressed."""
    entries: list[RepositoryRefEntry] = []
    for role, config_path, prefix in iter_declaration_files(repo_root):
        entries += _entries_of_file(role, config_path, prefix)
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


def find_outdated_updates(repo_root: Path, pins: str) -> list[RepositoryRefUpdate]:
    """Cross-reference every collected entry against its upstream and
    return the entries that are behind: a semver ref older than the latest
    tag with the same depth and flavor (``git ls-remote --tags``), a commit
    SHA contained in its upstream's newest release tag
    (:func:`release_contains`), or any other commit SHA that is not the
    default branch's tip (``git ls-remote <repository> HEAD``).

    Args:
        repo_root: repository root holding ``roles/``.
        pins: the run's mode from :data:`utils.update.rolling.MODES`; only
            the entries :func:`utils.update.rolling.select` keeps are
            looked up.
    """
    entries = rolling.select(collect_entries(repo_root), pins)
    repos = sorted({e.repository for e in entries})
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=resolve_max_fetch_workers()
    ) as pool:
        tags = pool.map(git_ls_remote_tags, repos)
        repo_tags: dict[str, list[str]] = dict(zip(repos, tags, strict=True))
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
        released = {
            (repo, sha): tag
            for (repo, sha, tag), ok in zip(candidates, contained, strict=True)
            if ok
        }
        sha_repos = sorted(
            {
                e.repository
                for e in entries
                if is_commit_sha(e.ref)
                and (e.tracks_tip or (e.repository, e.ref) not in released)
            }
        )
        heads = pool.map(git_ls_remote_head, sha_repos)
        repo_heads: dict[str, str | None] = dict(zip(sha_repos, heads, strict=True))

    updates: list[RepositoryRefUpdate] = []
    for entry in entries:
        target = _target_ref(entry, repo_tags, repo_heads, released)
        if target:
            updates.append(RepositoryRefUpdate(entry=entry, latest=target))
    return updates


def update_config_refs(config_path: Path, line_to_new_ref: dict[int, str]) -> bool:
    """Rewrite specific ``ref:`` lines in *config_path*. *line_to_new_ref*
    maps the 1-indexed line number to the desired new value."""
    text = config_path.read_text(  # nocheck: cache-read — read-then-write of the same file; cached read would go stale
        encoding="utf-8"
    )
    lines = text.splitlines(keepends=True)
    changed = False
    dropped: set[int] = set()
    for line_no, new_ref in line_to_new_ref.items():
        idx = line_no - 1
        if 0 <= idx < len(lines) and _rewrite_ref_line(lines, idx, new_ref, dropped):
            changed = True

    if changed:
        kept = (line for idx, line in enumerate(lines) if idx not in dropped)
        config_path.write_text("".join(kept), encoding="utf-8")
    return changed


def _rewrite_ref_line(
    lines: list[str], idx: int, new_ref: str, dropped: set[int]
) -> bool:
    """Args:
        lines: the file's lines with their line breaks, edited in place.
        idx: 0-based index of the ``ref:`` line to rewrite.
        new_ref: the value the line moves to.
        dropped: indexes of marker-only lines to delete, extended in place.

    Returns:
        Whether the line changed.
    """
    match = _REF_VALUE_RE.match(lines[idx].rstrip("\n"))
    if match is None or match.group("value") == new_ref:
        return False
    quote = match.group("quote")
    suffix = match.group("suffix")
    if is_commit_sha(match.group("value")) and not is_commit_sha(new_ref):
        suffix = rolling.drop_marker(suffix)
        dropped |= _retire_marker_above(lines, idx)
    rebuilt = f"{match.group('prefix')}{quote}{new_ref}{quote}{suffix}"
    if lines[idx].endswith("\n"):
        rebuilt += "\n"
    lines[idx] = rebuilt
    return True


def _retire_marker_above(lines: list[str], idx: int) -> set[int]:
    """Args:
        lines: the file's lines with their line breaks, edited in place.
        idx: 0-based index of a ``ref:`` line that moved to a release.

    Returns:
        The index of the nearest non-empty line above when it held nothing
        but the rolling marker and must go, else nothing. Only a comment line
        is edited: a data line's marker declares that line's own pin too.
    """
    above = idx - 1
    while above >= 0 and not lines[above].strip():
        above -= 1
    if above < 0 or not lines[above].lstrip().startswith("#"):
        return set()
    body = lines[above].rstrip("\n")
    retired = rolling.drop_marker(body)
    if retired == body:
        return set()
    if not retired.strip():
        return {above}
    lines[above] = retired + lines[above][len(body) :]
    return set()


def apply_updates(updates: list[RepositoryRefUpdate]) -> list[Path]:
    """Apply every update in *updates* to disk. Returns the list of
    config files that were actually modified."""
    grouped: dict[Path, dict[int, str]] = {}
    for update in updates:
        grouped.setdefault(update.entry.config_path, {})[update.entry.line] = (
            update.latest
        )

    changed_paths: list[Path] = []
    for config_path, line_to_new_ref in sorted(grouped.items()):
        if update_config_refs(config_path, line_to_new_ref):
            changed_paths.append(config_path)
    return changed_paths
