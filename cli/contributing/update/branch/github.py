from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from cli.contributing.update.merge.github import items

if TYPE_CHECKING:
    from collections.abc import Callable

    from cli.contributing.update.merge.github import Gh

MAIN_MERGED_STEP = "🔀 Assert the event's base commit is merged into the PR head"
MARKER = "<!-- infinito-nexus:base-merge -->"
COMMENT_AUTHOR = "github-actions[bot]"
POLL_ATTEMPTS = 10
POLL_WAIT_SECONDS = 3.0


def failed_steps(gh: Gh, repo: str, run_id: int) -> set[str]:
    return {
        step["name"]
        for step in items(
            gh,
            f"repos/{repo}/actions/runs/{run_id}/jobs?filter=latest&per_page=100",
            '.jobs[] | .steps[]? | select(.conclusion == "failure") | {name}',
        )
    }


def pull_request(gh: Gh, repo: str, number: int) -> dict[str, Any]:
    return json.loads(gh(["api", f"repos/{repo}/pulls/{number}"]))


def behind(gh: Gh, repo: str, base_ref: str, head_sha: str) -> tuple[int, str]:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        base_ref: the branch the pull request targets.
        head_sha: the pull request's head commit.

    Returns:
        the number of base commits the head lacks, and the base tip they
        were counted against.
    """
    found = json.loads(
        gh(
            [
                "api",
                f"repos/{repo}/compare/{quote(base_ref, safe='/')}...{head_sha}",
                "--jq",
                "{behind_by, base: .base_commit.sha}",
            ]
        )
    )
    return found["behind_by"], found["base"]


def update_branch(gh: Gh, repo: str, number: int, head_sha: str) -> None:
    gh(
        [
            "api",
            "--method",
            "PUT",
            f"repos/{repo}/pulls/{number}/update-branch",
            "-f",
            f"expected_head_sha={head_sha}",
        ]
    )


def _poll_pull_request(
    gh: Gh,
    repo: str,
    number: int,
    done: Callable[[dict[str, Any]], bool],
    sleep: Callable[[float], None],
) -> dict[str, Any]:
    pr = pull_request(gh, repo, number)
    for _ in range(POLL_ATTEMPTS - 1):
        if done(pr):
            break
        sleep(POLL_WAIT_SECONDS)
        pr = pull_request(gh, repo, number)
    return pr


def settled_pull_request(
    gh: Gh,
    repo: str,
    number: int,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """GitHub computes ``mergeable`` in the background and serves ``null`` until done."""
    return _poll_pull_request(
        gh, repo, number, lambda pr: pr["mergeable"] is not None, sleep
    )


def moved_pull_request(
    gh: Gh,
    repo: str,
    number: int,
    head_sha: str,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Returns: the pull request once its head left *head_sha* or it closed, else the last of ``POLL_ATTEMPTS`` reads."""
    return _poll_pull_request(
        gh,
        repo,
        number,
        lambda pr: pr["state"] != "open" or pr["head"]["sha"] != head_sha,
        sleep,
    )


def upsert_comment(gh: Gh, repo: str, number: int, body: str) -> None:
    """A person quoting ``MARKER`` must not get their comment overwritten."""
    text = f"{MARKER}\n{body}"
    own = [
        comment
        for comment in items(
            gh,
            f"repos/{repo}/issues/{number}/comments?per_page=100",
            ".[] | {id, body, login: .user.login}",
        )
        if comment["login"] == COMMENT_AUTHOR and MARKER in comment["body"]
    ]
    if own:
        gh(
            [
                "api",
                "--method",
                "PATCH",
                f"repos/{repo}/issues/comments/{own[0]['id']}",
                "-f",
                f"body={text}",
            ]
        )
        return
    gh(
        [
            "api",
            "--method",
            "POST",
            f"repos/{repo}/issues/{number}/comments",
            "-f",
            f"body={text}",
        ]
    )
