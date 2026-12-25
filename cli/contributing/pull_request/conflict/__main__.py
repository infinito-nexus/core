#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
from typing import TYPE_CHECKING, Any

from cli.contributing.update.branch.github import COMMENT_AUTHOR, poll, upsert_comment
from cli.contributing.update.merge import github as merge_github
from utils.github.markdown import code_span

if TYPE_CHECKING:
    from collections.abc import Sequence

    from cli.contributing.update.merge.github import Gh

    PullRequest = dict[str, Any]

MARKER = "<!-- infinito-nexus:conflict -->"
CONFLICT = """⚠️ This pull request is not tested, because it conflicts with its \
base {base}. The tests run on the merge of both branches, and there is no such \
merge while the conflict lasts.

To go on, check your branch out and run:

```sh
git fetch https://github.com/{repo}.git {ref}
git merge FETCH_HEAD
```

Git then lists the files in conflict. Edit them, run `git add` on them, then \
`git commit` and `git push`. The push starts the tests."""
SOLVED = """✅ The conflict with the base is solved.

A push starts the tests. If nobody pushed and only the base moved, no test has \
started: close and reopen the pull request to start them."""

QUERY = """query($owner: String!, $name: String!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: OPEN, first: 50, after: $endCursor) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number
        mergeable
        baseRefName
        comments(first: 50, orderBy: {field: UPDATED_AT, direction: DESC}) {
          nodes { body author { __typename login } }
        }
      }
    }
  }
}"""
AUTHOR = {"__typename": "Bot", "login": COMMENT_AUTHOR.removesuffix("[bot]")}


def open_pull_requests(gh: Gh, repo: str) -> list[PullRequest]:
    owner, _, name = repo.partition("/")
    out = gh(
        [
            "api",
            "graphql",
            "--paginate",
            "-f",
            f"query={QUERY}",
            "-f",
            f"owner={owner}",
            "-f",
            f"name={name}",
            "--jq",
            ".data.repository.pullRequests.nodes[]",
        ]
    )
    return [json.loads(line) for line in out.splitlines()]


def settled_pull_requests(gh: Gh, repo: str, number: int | None) -> list[PullRequest]:
    """
    GitHub computes ``mergeable`` after a push to either branch, and only once
    somebody asks for it.

    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        number: the one pull request to read, ``None`` for every open one.

    Returns:
        the pull requests, as soon as GitHub knows ``mergeable`` of all of
        them or the attempts are used up.
    """
    return poll(
        lambda: [
            pr
            for pr in open_pull_requests(gh, repo)
            if number is None or pr["number"] == number
        ],
        lambda found: all(pr["mergeable"] != "UNKNOWN" for pr in found),
    )


def notice(pr: PullRequest) -> str | None:
    """
    Args:
        pr: a pull request with its comments.

    Returns:
        what its conflict comment says below the marker, ``None`` without one.
    """
    return next(
        (
            comment["body"].removeprefix(f"{MARKER}\n")
            for comment in pr["comments"]["nodes"]
            if comment["author"] == AUTHOR and comment["body"].startswith(MARKER)
        ),
        None,
    )


def due_text(pr: PullRequest, repo: str) -> str | None:
    """
    Args:
        pr: a pull request with its comments.
        repo: ``owner/name`` it targets.

    Returns:
        what its conflict comment must say from now on, ``None`` when nothing
        is to be written.
    """
    text = None
    if pr["mergeable"] == "CONFLICTING":
        ref = pr["baseRefName"]
        text = CONFLICT.format(base=code_span(ref), repo=repo, ref=shlex.quote(ref))
    elif pr["mergeable"] == "MERGEABLE" and notice(pr) is not None:
        text = SOLVED
    return None if text == notice(pr) else text


def reconcile(gh: Gh, repo: str, number: int | None) -> int:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        number: the one pull request to look at, ``None`` for every open one.

    Returns:
        ``1`` when a comment could not be written, ``0`` otherwise. The other
        pull requests get theirs in both cases.
    """
    failed = 0
    for pr in settled_pull_requests(gh, repo, number):
        if pr["mergeable"] == "UNKNOWN":
            print(
                f"#{pr['number']}: GitHub does not know yet, the next run looks again."
            )
        text = due_text(pr, repo)
        if text is None:
            continue
        try:
            upsert_comment(gh, repo, pr["number"], MARKER, text)
        except subprocess.SubprocessError as error:
            print(f"#{pr['number']}: {type(error).__name__}", file=sys.stderr)
            failed = 1
            continue
        print(f"#{pr['number']}: {pr['mergeable']}, comment written.")
    return failed


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Keep one comment on every open pull request that conflicts with "
            "its base, and mark it solved once the conflict is gone."
        )
    )
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--pr", type=int, help="Look at this pull request only")
    args = parser.parse_args(argv)
    return reconcile(merge_github.run_gh, args.repo, args.pr)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
