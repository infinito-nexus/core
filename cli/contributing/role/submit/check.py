from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from cli.administration.roles.manifest import entry_errors
from cli.contributing.role.audit.findings import audit
from cli.contributing.role.repository.render import repository_name
from cli.contributing.role.submit.entry import (
    Verified,
    build_entry,
    head_commit,
    read_release,
    slug_of,
)
from cli.contributing.role.submit.run import run_errors
from cli.contributing.role.verify.hashes import sha256
from utils.roles.custom import is_custom

if TYPE_CHECKING:
    from pathlib import Path

    from cli.contributing.role.audit.findings import CoreTree
    from cli.contributing.role.submit.entry import Release

_RUN = re.compile(r"https://github\.com/(?P<slug>[^/]+/[^/]+)/actions/runs/(?P<id>\d+)")


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, dt.date):
        return value.isoformat()
    return value


@dataclass(frozen=True)
class Submission:
    """
    Args:
        role: the role the registry entry is keyed by.
        entry: its registry entry.
        repository: a clone of the role repository checked out at the
            entry's tag and named like the repository.
        run: the verify run the entry records, as the REST API returns it.
        job_list: the bytes of that run's ``job-list.json`` artefact.
    """

    role: str
    entry: dict[str, Any]
    repository: Path
    run: dict[str, Any]
    job_list: bytes


def _field_errors(submission: Submission, release: Release, plain: dict) -> list[str]:
    verified = plain["verified"]
    expected = build_entry(
        release,
        plain["maintainer"],
        Verified(verified["run"], verified["at"], sha256(submission.job_list)),
        plain["bundled"],
    )
    return [
        f"{key}: the registry holds {plain.get(key)!r}, the repository at "
        f"{plain['version']} and its verify run give {value!r}"
        for key, value in expected.items()
        if plain.get(key) != value
    ]


def _run_errors(submission: Submission, release: Release, plain: dict) -> list[str]:
    slug = slug_of(plain["url"], submission.role)
    if slug is None:
        return [
            f"url: {plain['url']} is not the GitHub repository of {submission.role}"
        ]
    return run_errors(
        submission.run,
        slug,
        release.commit,
        release.core.commit,
        plain["verified"]["run"],
    )


def submission_errors(submission: Submission, core: CoreTree) -> list[str]:
    """
    Args:
        submission: the registry entry and what its role repository and
            verify run give.
        core: the core checkout the submission targets.

    Returns:
        One line per failed check: the entry's own validation, its tag and
        commit, every field the repository gives at that tag (description,
        licence, core pin, path), the audit of the repository, the verify
        run and the job-list hash.
    """
    errors = entry_errors(submission.role, submission.entry)
    if errors:
        return errors
    plain = _plain(submission.entry)
    repository = submission.repository
    release, errors = read_release(repository, plain["url"], plain["version"])
    if release is None:
        return errors
    if head_commit(repository) != release.commit:
        errors.append(f"commit: {repository} is not checked out at {plain['version']}")
    if release.role != submission.role:
        errors.append(
            f"role: the repository holds {release.role}, not {submission.role}"
        )
    errors.extend(_field_errors(submission, release, plain))
    errors.extend(f"audit: {finding.line()}" for finding in audit(repository, core))
    errors.extend(_run_errors(submission, release, plain))
    return errors


def changed(base: dict[str, Any], head: dict[str, Any]) -> tuple[list[dict], list[str]]:
    """
    Args:
        base: the registry of the pull request's base.
        head: the registry the pull request proposes.

    Returns:
        One matrix row per official entry the pull request adds or changes:
        ``role``, ``slug``, ``directory``, ``version``, ``core_version`` and
        ``run_id``, every value checked against its pattern before a workflow
        reads it; and one error per entry whose values fail that check.
    """
    rows: list[dict] = []
    errors: list[str] = []
    for key, entry in sorted(head.items(), key=lambda item: str(item[0])):
        role = str(key)
        if is_custom(role) or base.get(role) == entry:
            continue
        row, problems = _row(role, entry)
        errors.extend(problems)
        if row is not None:
            rows.append(row)
    return rows, errors


def _row(role: str, entry: object) -> tuple[dict | None, list[str]]:
    errors = entry_errors(role, entry)
    if errors:
        return None, errors
    plain = _plain(entry)
    slug = slug_of(plain["url"], role)
    run = _RUN.fullmatch(plain["verified"]["run"])
    if slug is None or run is None or run["slug"] != slug:
        problem = (
            f"{role}: url or verified.run names another repository than "
            f"{repository_name(role)}; re-run the submit CLI"
        )
        return None, [problem]
    row = {
        "role": role,
        "slug": slug,
        "directory": slug.partition("/")[2],
        "version": plain["version"],
        "core_version": plain["infinito"]["version"],
        "run_id": run["id"],
    }
    return row, []
