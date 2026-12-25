from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from cli.contributing.update.branch import github as branch_github
from cli.contributing.update.merge import github as merge_github

if TYPE_CHECKING:
    from cli.contributing.update.merge.github import Gh

PullRequest = dict[str, Any]

_STREAM = re.compile(r"(update/.+)-\d{8}-[0-9a-f]{7}")
CI_WORKFLOW = ".github/workflows/entry-pr-change-orchestrate.yml"
FAILED_CONCLUSIONS = frozenset({"failure", "cancelled", "timed_out"})


def stream(branch: str) -> str | None:
    """
    Args:
        branch: the head branch of an update pull request.

    Returns:
        the branch without its ``-<YYYYMMDD>-<fingerprint>`` suffix, which
        every pull request of one updater job and scope shares; ``None`` for
        a branch the updater did not name.
    """
    match = _STREAM.fullmatch(branch)
    return match.group(1) if match else None


def from_repo(pr: PullRequest, repo: str) -> bool:
    """
    Args:
        pr: a pull request; GitHub serves ``head.repo`` as ``null`` once the
            fork it came from was deleted.
        repo: ``owner/name``.

    Returns:
        ``True`` when its head branch lives in *repo*.
    """
    head_repo = pr["head"]["repo"]
    return head_repo is not None and head_repo["full_name"] == repo


def post_comment(gh: Gh, repo: str, number: int, body: str) -> None:
    gh(
        [
            "api",
            "--method",
            "POST",
            f"repos/{repo}/issues/{number}/comments",
            "-f",
            f"body={body}",
        ]
    )


def close(gh: Gh, repo: str, number: int) -> None:
    gh(
        [
            "api",
            "--method",
            "PATCH",
            f"repos/{repo}/pulls/{number}",
            "-f",
            "state=closed",
        ]
    )


def comment_and_close(gh: Gh, repo: str, number: int, body: str) -> None:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        number: the pull request to close.
        body: the comment that explains why.
    """
    post_comment(gh, repo, number, body)
    close(gh, repo, number)


def open_pull_request(gh: Gh, repo: str, number: int) -> PullRequest | None:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        number: the pull request to look up afresh.

    Returns:
        it as GitHub serves it right now, or ``None`` when it is not open.
    """
    pr = branch_github.pull_request(gh, repo, number)
    return pr if pr["state"] == "open" else None


def head_of(gh: Gh, repo: str, number: int) -> str | None:
    pr = open_pull_request(gh, repo, number)
    return pr["head"]["sha"] if pr is not None else None


def paths(gh: Gh, repo: str, number: int) -> set[str]:
    return set(merge_github.changed_paths(gh, repo, number))


def foreign_commits(gh: Gh, repo: str, number: int, author: str) -> list[str]:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        number: the pull request to inspect.
        author: the login of the updater app.

    Returns:
        one ``<short sha> <subject>`` line per commit not authored by *author*.
    """
    commits = merge_github.items(
        gh,
        f"repos/{repo}/pulls/{number}/commits?per_page=100",
        '.[] | {sha, login: .author.login, subject: (.commit.message | split("\\n")[0])}',
    )
    return [
        f"- `{commit['sha'][:7]}` {commit['subject']}"
        for commit in commits
        if commit["login"] != author
    ]


def failed_ci_runs(runs_gh: Gh, repo: str, sha: str) -> list[int]:
    """
    Args:
        runs_gh: runs ``gh`` with a token that may read workflow runs.
        repo: ``owner/name``.
        sha: a pull request's head commit.

    Returns:
        the ids of the non-skipped runs of the pull request CI workflow when
        no workflow run of the commit is unfinished and every one of them
        failed, was cancelled or timed out; empty otherwise, also when there
        is no such run.
    """
    runs = merge_github.items(
        runs_gh,
        f"repos/{repo}/actions/runs?head_sha={sha}&per_page=100",
        ".workflow_runs[] | {id, status, conclusion, path}",
    )
    if any(run["status"] != "completed" for run in runs):
        return []
    ci = [
        run
        for run in runs
        if run["path"] == CI_WORKFLOW and run["conclusion"] != "skipped"
    ]
    if not all(run["conclusion"] in FAILED_CONCLUSIONS for run in ci):
        return []
    return [run["id"] for run in ci]
