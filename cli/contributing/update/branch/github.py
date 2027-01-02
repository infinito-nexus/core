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


def targets_default_branch(pr: dict[str, Any]) -> bool:
    return pr["base"]["ref"] == pr["base"]["repo"]["default_branch"]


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


def poll(read: Callable[[], Any], done: Callable[[Any], bool]) -> Any:
    """
    Args:
        read: asks GitHub once.
        done: whether an answer needs no further question.

    Returns:
        the first answer that is done, or the last one once ``POLL_ATTEMPTS``
        are used up.
    """
    found = read()
    for _ in range(POLL_ATTEMPTS - 1):
        if done(found):
            break
        time.sleep(POLL_WAIT_SECONDS)
        found = read()
    return found


def settled_pull_request(gh: Gh, repo: str, number: int) -> dict[str, Any]:
    """GitHub computes ``mergeable`` in the background and serves ``null`` until done."""
    return poll(
        lambda: pull_request(gh, repo, number),
        lambda pr: pr["mergeable"] is not None,
    )


def moved_pull_request(gh: Gh, repo: str, number: int, head_sha: str) -> dict[str, Any]:
    return poll(
        lambda: pull_request(gh, repo, number),
        lambda pr: pr["state"] != "open" or pr["head"]["sha"] != head_sha,
    )


def upsert_comment(gh: Gh, repo: str, number: int, marker: str, body: str) -> None:
    """
    A person quoting *marker* must not get their comment overwritten, and a
    sticky comment quoting a stranger's text must not pass for another one.

    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        number: the pull request that gets the comment.
        marker: the HTML comment that opens this kind of sticky comment.
        body: the text below the marker.
    """
    text = f"{marker}\n{body}"
    own = [
        comment
        for comment in items(
            gh,
            f"repos/{repo}/issues/{number}/comments?per_page=100",
            ".[] | {id, body, login: .user.login}",
        )
        if comment["login"] == COMMENT_AUTHOR and comment["body"].startswith(marker)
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
