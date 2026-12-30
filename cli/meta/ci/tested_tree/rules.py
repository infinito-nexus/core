"""
Raises:
    RefusedError: a condition does not hold.
    LookupError, TypeError, ValueError: GitHub answered in another shape.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

BRANCH = "main"
ENTRY = ".github/workflows/entry-pr-change-orchestrate.yml"
EVENT = "pull_request"
ORCHESTRATOR = "ci-orchestrator"
GROUPS = {
    "lint": "call-lint.yml",
    "test": "call-test.yml",
    "build-ci-images": "call-images-build-ci.yml",
}
RECORDER = f"{ORCHESTRATOR} / build-ci-images / 🏷️ One tag per distro"
STEPS = {
    "🧩 Render the role skeleton sample roles": (
        "skipped",
        "lint and tests ran together with sample roles that main does not hold",
    ),
    "💾 Save the ansible-lint stamp of a green run": (
        "success",
        "ansible-lint did not run again, it trusted an earlier run",
    ),
}
SILENT = ("cancelled", "skipped", None)
MAX_AGE = timedelta(days=1)
_RECORD_RE = re.compile(r"\S+Z ci-image ([a-z0-9]+) (sha256:[0-9a-f]{64})")


class RefusedError(Exception):
    """The condition that does not hold, worded as the end of a sentence."""


class RedError(RefusedError):
    """A job of lint, tests or images failed, so no older run of the tree counts."""


class IdleError(RefusedError):
    """The run started no job of lint, tests or images, as after a new label."""


def merged_pull(pulls: list[Any], repository: str, commit: str) -> dict[str, Any]:
    """Args:
        pulls: the pull requests GitHub links to the commit.
        repository: owner and name of this repository.
        commit: the commit main moved to.

    Returns:
        The one pull request whose merge is the commit.

    Raises:
        RefusedError: there is no such pull request, or it comes from a fork.
    """
    merged = [
        pull
        for pull in pulls
        if pull["merged_at"]
        and pull["merge_commit_sha"] == commit
        and pull["base"]["ref"] == BRANCH
        and pull["base"]["repo"]["full_name"] == repository
    ]
    if len(merged) != 1:
        raise RefusedError("the commit is not the merge of one pull request")
    [pull] = merged
    if (pull["head"]["repo"] or {}).get("full_name") != repository:
        raise RefusedError(f"pull request #{pull['number']} comes from a fork")
    return pull


def workflow_folder(root: dict[str, Any]) -> str:
    """Args:
        root: the top level of a Git tree.

    Returns:
        The object id of its ``.github`` folder.
    """
    if root["truncated"]:
        raise RefusedError("GitHub cut the list of files short")
    [folder] = [entry["sha"] for entry in root["tree"] if entry["path"] == ".github"]
    return folder


def complete(answer: dict[str, Any], key: str) -> list[Any]:
    """Args:
        answer: a list GitHub answers with, all pages joined.
        key: name of the list inside the answer.

    Returns:
        The list.

    Raises:
        RefusedError: GitHub counts more or fewer entries than it sent.
    """
    if answer["total_count"] != len(answer[key]):
        raise RefusedError(f"GitHub sent only a part of its {key}")
    return answer[key]


def runs_of_pull(
    runs: Iterable[dict[str, Any]], repository: str, pull: dict[str, Any]
) -> list[dict[str, Any]]:
    """Args:
        runs: workflow runs of the last commit of the pull request.
        repository: owner and name of this repository.
        pull: the merged pull request.

    Returns:
        The runs the pull request itself started, newest first. A run started
        by hand, by a push or for a fork is left out.
    """
    own = [
        run
        for run in runs
        if run["event"] == EVENT
        and run["path"].split("@")[0] == ENTRY
        and run["head_sha"] == pull["head"]["sha"]
        and run["repository"]["full_name"] == repository
        and run["head_repository"]["full_name"] == repository
    ]
    return sorted(own, key=lambda run: run["id"], reverse=True)


def tested_commit(run: dict[str, Any], repository: str, number: int) -> str | None:
    """Args:
        run: a run of the pull request.
        repository: owner and name of this repository.
        number: number of the pull request.

    Returns:
        The merge commit the run tested, as GitHub itself noted it for the
        workflows the run called; ``None`` when the run called other ones or
        names more than one commit.
    """
    folder = f"{repository}/.github/workflows/"
    called = [
        entry
        for entry in run["referenced_workflows"]
        if entry["path"].startswith(folder)
    ]
    origins = {(entry["sha"], entry.get("ref")) for entry in called}
    if len(origins) != 1:
        return None
    [(commit, ref)] = origins
    needed = {f"{folder}{name}@{commit}" for name in GROUPS.values()}
    if ref != f"refs/pull/{number}/merge" or not needed <= {
        entry["path"] for entry in called
    }:
        return None
    return commit


def _checked_jobs(jobs: Collection[dict[str, Any]]) -> list[dict[str, Any]]:
    """Args:
        jobs: every job of the latest attempt of a run.

    Returns:
        The jobs of lint, tests and images.

    Raises:
        IdleError: one of the three has no job.
    """
    checked: list[dict[str, Any]] = []
    for group in GROUPS:
        name = f"{ORCHESTRATOR} / {group}"
        members = [
            job
            for job in jobs
            if job["name"] == name or job["name"].startswith(f"{name} / ")
        ]
        if not members:
            raise IdleError(f"the run has no job of {group}")
        checked += members
    return checked


def _require_success(jobs: Collection[dict[str, Any]]) -> None:
    """Args:
        jobs: the jobs of lint, tests and images.

    Raises:
        RedError: one of them failed.
        RefusedError: one of them was cancelled, skipped or did not end.
    """
    red = [job for job in jobs if job["conclusion"] not in ("success", *SILENT)]
    silent = [job for job in jobs if job["conclusion"] in SILENT]
    for error, missed in ((RedError, red), (RefusedError, silent)):
        if missed:
            ended = missed[0]["conclusion"] or "unfinished"
            raise error(f"the job '{missed[0]['name']}' is {ended}, not green")


def _require_steps(jobs: Collection[dict[str, Any]]) -> None:
    """Args:
        jobs: the jobs of lint, tests and images. GitHub itself writes down
            how each of their steps ended.

    Raises:
        RefusedError: a step of :data:`STEPS` is missing or ended otherwise.
    """
    steps = [step for job in jobs for step in job["steps"]]
    for name, (wanted, otherwise) in STEPS.items():
        if {step["conclusion"] for step in steps if step["name"] == name} != {wanted}:
            raise RefusedError(otherwise)


def green_recorder(jobs: Collection[dict[str, Any]], now: datetime) -> int:
    """Args:
        jobs: every job of the latest attempt of a run.
        now: time of the decision.

    Returns:
        Id of the job that wrote the image digests down.

    Raises:
        RedError: a job of lint, tests or images failed.
        RefusedError: one of them is missing, did not end with success, checked
            something else than the tree, or ended more than a day ago.
    """
    checked = _checked_jobs(jobs)
    _require_success(checked)
    _require_steps(checked)
    oldest = min(datetime.fromisoformat(job["completed_at"]) for job in checked)
    if now - oldest > MAX_AGE:
        raise RefusedError("the result is older than one day")
    recorders = [job["id"] for job in checked if job["name"] == RECORDER]
    if len(recorders) != 1:
        raise RefusedError("no single job wrote the image digests down")
    return recorders[0]


def recorded_images(log: str, distros: Collection[str]) -> dict[str, str]:
    """Args:
        log: log of the job that tagged the images. Only the runner of that
            job writes it, unlike an artifact or a tag.
        distros: the distributions main needs an image of.

    Returns:
        The image digest of each distribution.

    Raises:
        RefusedError: the log does not name each distribution exactly once.
    """
    records = [
        match.groups() for match in map(_RECORD_RE.fullmatch, log.splitlines()) if match
    ]
    if sorted(distro for distro, _ in records) != sorted(distros):
        raise RefusedError("the run wrote down no single digest for every image")
    return dict(records)
