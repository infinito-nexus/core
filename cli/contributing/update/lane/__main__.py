#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import TYPE_CHECKING

from cli.contributing.update.merge import gate, github, rules

if TYPE_CHECKING:
    from collections.abc import Sequence

    from cli.contributing.update.merge.github import Gh
    from cli.contributing.update.merge.rules import Rule


def fast_lane(
    gh: Gh, repo: str, number: int, base: str, declared: tuple[Rule, ...]
) -> Rule | None:
    """The fast-lane rule pull request *number* takes, if any.

    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        number: the pull request.
        base: the branch the merger accepts as target.
        declared: the parsed ``CI_AUTO_MERGE_RULES``; empty reads nothing.

    Returns:
        the matching rule when the merger would also accept the pull request
        itself (update bot, its branch prefix, this repository, no draft,
        *base*, update label), else ``None``, so the deploy matrix is never
        skipped for a pull request nobody merges automatically.
    """
    if not declared:
        return None
    pr = json.loads(gh(["api", f"repos/{repo}/pulls/{number}"]))
    if gate.pull_request_refusals(pr, repo, base):
        return None
    return rules.matching(declared, pr)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Write fast_lane=true when a pull request matches a "
            f"{rules.RULES_VARIABLE} rule, so its CI skips the deploy matrix."
        )
    )
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--pr", required=True, type=int, help="Pull request number")
    parser.add_argument("--base", required=True, help="Branch the merger accepts")
    parser.add_argument(
        "--rules",
        required=True,
        help=f"Value of {rules.RULES_VARIABLE}; empty declares no fast lane",
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="File the fast_lane step output is appended to",
    )
    args = parser.parse_args(argv)
    try:
        declared = rules.parsed(args.rules)
    except ValueError as error:
        print(f"::warning::{error}; every pull request takes the full pipeline.")
        declared = ()

    rule = fast_lane(github.run_gh, args.repo, args.pr, args.base, declared)
    if rule is None:
        print(f"#{args.pr} takes the full pipeline.")
    else:
        print(f"#{args.pr} takes the fast lane: {rule.describe()}.")
    with args.output.open("a", encoding="utf-8") as handle:
        handle.write(f"fast_lane={'false' if rule is None else 'true'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
