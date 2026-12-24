from __future__ import annotations

import io
import json
import re
import zipfile
import zlib
from collections import Counter
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Any

from utils.github.role_proof.model import (
    ARTIFACT_PREFIX,
    PROOF_FILE,
    Proof,
    ProofError,
    parsed,
    row_of,
    title_label,
    valid_role,
)
from utils.github.role_proof.verdict import GREEN, Installation

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from cli.contributing.update.merge.github import Gh
    from utils.github.variant.label import Label

MAX_PROOF_BYTES = 1024 * 1024
_CALLERS = 2
"""GitHub names the two calling workflows in front of a deploy row's own title,
and that title may hold the separator too."""
_BATCH = re.compile("[0-9]\ufe0f?\u20e3 Batch(?: ⭐)?")
_PLANS_ROWS = re.compile(r"🔍 Batch [0-9]+(?: ⭐)?")
_NEVER_STARTED = "skipped"
_PLAIN_ZIP = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
_BROKEN_ZIP = (
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
    KeyError,
    OSError,
    OverflowError,
    RuntimeError,
    ValueError,
)


@dataclass(frozen=True)
class Run:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        base: the default branch, the only one a judged pull request targets.
        number: the run whose deploy rows are over.
        commit: the commit it deployed.
    """

    gh: Gh
    repo: str
    base: str
    number: int
    commit: str

    @property
    def url(self) -> str:
        return f"https://github.com/{self.repo}/actions/runs/{self.number}"

    def listed(self, path: str, jq: str) -> list[dict[str, Any]]:
        """
        Args:
            path: a paginated REST list of the repository.
            jq: a filter that prints one JSON object per entry and line.
        """
        address = f"repos/{self.repo}/{path}"
        out = self.gh(["api", "--paginate", address, "--jq", jq]).decode("utf-8")
        return [json.loads(line) for line in out.split("\n") if line]


def held_roles(run: Run) -> frozenset[str]:
    """
    Returns:
        every name below ``roles/`` of the tested commit, whatever it is, so a
        role that became a link does not count as removed.
    """
    entries = run.listed(f"git/trees/{run.commit}:roles", ".tree[] | {path}")
    return frozenset(entry["path"] for entry in entries)


def installations(
    run: Run, held: frozenset[str], decode: Callable[[str], str | None]
) -> tuple[Installation, ...]:
    """
    Args:
        run: the finished run.
        held: the roles its commit holds.
        decode: the role id a display name stands for, None when unknown.

    Returns:
        every deploy row of the run, by title.
    """
    rows = _rows(run)
    seen = Counter(title for title, _ in rows)
    uploads = _uploads(run)

    @cache
    def read(name: str) -> Proof | None:
        return _read(run, uploads[name]) if name in uploads else None

    found = []
    for title, job in rows:
        label = title_label(title)
        role = _role(label, decode) if label else None
        proof = None
        if label and seen[title] == 1:
            proof = _proof(run.commit, title, label, [role] if role else held, read)
        found.append(Installation(job["id"], job["conclusion"], label, role, proof))
    return tuple(found)


def _role(label: Label, decode: Callable[[str], str | None]) -> str | None:
    """The name can be any text, also a path or one too long for a file system."""
    try:
        role = decode(label.name)
    except OSError:
        return None
    return role if role and valid_role(role) else None


def _rows(run: Run) -> list[tuple[str, dict[str, Any]]]:
    """
    Returns:
        title and job of every job of a batch that started. The one that plans
        the rows of a batch is among them only when it broke, since those rows
        are then missing.
    """
    rows = []
    for job in run.listed(
        f"actions/runs/{run.number}/jobs?filter=latest&per_page=100",
        ".jobs[] | {id, name, conclusion}",
    ):
        *callers, title = job["name"].split(" / ", _CALLERS)
        planned = _PLANS_ROWS.fullmatch(title) and job["conclusion"] == GREEN
        if (
            len(callers) == _CALLERS
            and _BATCH.fullmatch(callers[-1])
            and job["conclusion"] != _NEVER_STARTED
            and not planned
        ):
            rows.append((title, job))
    return sorted(rows, key=lambda row: (row[0], row[1]["id"]))


def _uploads(run: Run) -> dict[str, dict[str, Any]]:
    """A later upload can have the smaller number, so the time decides.

    Returns:
        artifact name -> the newest upload of that name.
    """
    uploads = run.listed(
        f"actions/runs/{run.number}/artifacts?per_page=100",
        ".artifacts[] | {id, name, expired, size_in_bytes, created_at}",
    )
    return {
        upload["name"]: upload
        for upload in sorted(uploads, key=lambda upload: upload["created_at"])
        if upload["name"].startswith(ARTIFACT_PREFIX)
    }


def _proof(
    commit: str,
    title: str,
    label: Label,
    roles: Iterable[str],
    read: Callable[[str], Proof | None],
) -> Proof | None:
    """
    Args:
        commit: the commit the run deployed.
        title: the title of the job.
        label: what the title says about the row.
        roles: the roles the row can be for.
        read: the valid result file an artifact name stands for.

    Returns:
        the one result file that says about itself what the job says, None when
        there is no such file or more than one.
    """
    fitting = []
    for role in roles:
        row = row_of(label, role)
        proof = read(row.artifact)
        if proof and (proof.commit, proof.label, proof.row) == (commit, title, row):
            fitting.append(proof)
    return fitting[0] if len(fitting) == 1 else None


def _read(run: Run, upload: dict[str, Any]) -> Proof | None:
    """
    Returns:
        what the upload holds, None when that is no valid result file.

    Raises:
        subprocess.SubprocessError: GitHub refused the download, which says
            nothing about the file.
    """
    if upload["expired"] or upload["size_in_bytes"] > MAX_PROOF_BYTES:
        return None
    blob = run.gh(["api", f"repos/{run.repo}/actions/artifacts/{upload['id']}/zip"])
    try:
        return parsed(_member(blob).decode("utf-8"))
    except (ProofError, *_BROKEN_ZIP):
        return None


def _member(blob: bytes) -> bytes:
    """Read in memory and never extracted, so no member name can reach a path.

    Args:
        blob: the artifact as the REST API serves it.

    Returns:
        the result file, cut at ``MAX_PROOF_BYTES``, which leaves a longer one
        unreadable.
    """
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        member = archive.getinfo(PROOF_FILE)
        if member.compress_type not in _PLAIN_ZIP:
            raise ProofError("not packed the way the upload does")
        with archive.open(member) as handle:
            return handle.read(MAX_PROOF_BYTES)
