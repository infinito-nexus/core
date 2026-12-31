#!/usr/bin/env python3
from __future__ import annotations

import argparse
import subprocess
import sys
from typing import TYPE_CHECKING

from cli.contributing.update.branch import github as branch_github
from cli.contributing.update.merge import github as merge_github

if TYPE_CHECKING:
    from collections.abc import Sequence

    from cli.contributing.update.merge.github import Gh


def land(gh: Gh, repo: str, number: int, sha: str) -> bool:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        number: the pull request the merge gate passed.
        sha: the head commit the merge must find.

    Returns:
        whether the merge was requested; the pull request is read right
        before, and one that does not target the default branch stays open.

    Raises:
        subprocess.CalledProcessError: GitHub refused the merge.
    """
    pr = branch_github.pull_request(gh, repo, number)
    if not branch_github.targets_default_branch(pr):
        return False
    gh(
        [
            "api",
            "--method",
            "PUT",
            f"repos/{repo}/pulls/{number}/merge",
            "-f",
            "merge_method=merge",
            "-f",
            f"sha={sha}",
        ]
    )
    return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Merge an update pull request the merge gate passed, at its tested "
            "head and only while it targets the default branch."
        )
    )
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--pr", required=True, type=int, help="Pull request")
    parser.add_argument("--sha", required=True, help="Head the merge must find")
    args = parser.parse_args(argv)
    try:
        landed = land(merge_github.run_gh, args.repo, args.pr, args.sha)
    except subprocess.CalledProcessError as error:
        print((error.stderr or b"").decode("utf-8", errors="replace"), file=sys.stderr)
        return 1
    if not landed:
        print(f"#{args.pr} stays open: it does not target the default branch.")
        return 1
    print(f"#{args.pr} merged at {args.sha}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
