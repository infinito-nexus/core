#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from cli.contributing.update.branch import github as branch_github
from cli.contributing.update.merge import github as merge_github

if TYPE_CHECKING:
    from collections.abc import Sequence

    from cli.contributing.update.merge.github import Gh

_STREAM = re.compile(r"(update/.+)-\d{8}-[0-9a-f]{7}")
BODY = (
    "🧹 Closed automatically: #{newer} updated the same pins of `{stream}` "
    "to a newer version and merged, and this pull request now conflicts "
    "with `{base}`. The next update run opens a fresh one if a newer "
    "version is still pending."
)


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


def candidates(
    merged: dict[str, Any], open_prs: list[dict[str, Any]], repo: str
) -> list[dict[str, Any]]:
    """
    Args:
        merged: the update pull request that just merged.
        open_prs: the open pull requests against its base.
        repo: ``owner/name``.

    Returns:
        the open pull requests the same author opened earlier from this
        repository on the same update stream.
    """
    key = stream(merged["head"]["ref"])
    if key is None:
        return []
    return [
        pr
        for pr in open_prs
        if pr["number"] < merged["number"]
        and stream(pr["head"]["ref"]) == key
        and (pr["head"].get("repo") or {}).get("full_name") == repo
        and pr["user"]["login"] == merged["user"]["login"]
    ]


def supersede(gh: Gh, repo: str, number: int) -> list[int]:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        number: the update pull request that merged.

    Returns:
        the numbers of the pull requests it closed. One whose mergeability
        GitHub still computes, or that still merges cleanly, stays open.
    """
    merged = branch_github.pull_request(gh, repo, number)
    if not merged.get("merged"):
        print(f"#{number} is not merged; nothing supersedes.")
        return []
    base = merged["base"]["ref"]
    open_prs = merge_github.items(
        gh,
        f"repos/{repo}/pulls?state=open&base={quote(base, safe='')}&per_page=100",
        ".[]",
    )
    closed: list[int] = []
    for older in candidates(merged, open_prs, repo):
        pr = branch_github.settled_pull_request(gh, repo, older["number"])
        if pr["state"] != "open" or pr["mergeable"] is not False:
            print(f"#{older['number']} stays open: mergeable is {pr['mergeable']}.")
            continue
        body = BODY.format(newer=number, stream=stream(older["head"]["ref"]), base=base)
        gh(
            [
                "api",
                "--method",
                "POST",
                f"repos/{repo}/issues/{older['number']}/comments",
                "-f",
                f"body={body}",
            ]
        )
        gh(
            [
                "api",
                "--method",
                "PATCH",
                f"repos/{repo}/pulls/{older['number']}",
                "-f",
                "state=closed",
            ]
        )
        print(f"#{older['number']} closed: superseded by #{number}.")
        closed.append(older["number"])
    return closed


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "After an update pull request merged, close the older open pull "
            "requests of its update stream that now conflict with the base."
        )
    )
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--pr", required=True, type=int, help="The merged pull request")
    args = parser.parse_args(argv)
    supersede(merge_github.run_gh, args.repo, args.pr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
