#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import re
from typing import TYPE_CHECKING
from urllib.parse import quote

from cli.contributing.update.branch import github as branch_github
from cli.contributing.update.merge import github as merge_github

from .pulls import comment_and_close, from_repo, stream
from .sweep import Sweep, sweep

if TYPE_CHECKING:
    from collections.abc import Sequence

    from cli.contributing.update.merge.github import Gh

    from .pulls import PullRequest

_CONFIRMED = re.compile(r"(\d+)@([0-9a-f]{40})")
ANY = "any"
RUNS_ENV = "RUNS_GH_TOKEN"
BODY = (
    "🧹 Closed automatically: #{newer} updated the same pins of `{stream}` "
    "to a newer version and merged, and this pull request now conflicts "
    "with `{base}`. The next update run opens a fresh one if a newer "
    "version is still pending."
)


def candidates(
    merged: PullRequest, open_prs: list[PullRequest], repo: str
) -> list[PullRequest]:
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
        and from_repo(pr, repo)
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
        comment_and_close(gh, repo, older["number"], body)
        print(f"#{older['number']} closed: superseded by #{number}.")
        closed.append(older["number"])
    return closed


def parse_confirmed(
    parser: argparse.ArgumentParser, value: str
) -> frozenset[tuple[int, str]] | None:
    """
    Args:
        parser: reports a malformed entry.
        value: ``any``, or the comma-separated ``<number>@<head sha>`` list a
            dry run printed; empty confirms nothing.

    Returns:
        the confirmed pairs, or ``None`` for ``any``.
    """
    if value == ANY:
        return None
    pairs: set[tuple[int, str]] = set()
    for entry in filter(None, value.split(",")):
        match = _CONFIRMED.fullmatch(entry)
        if match is None:
            parser.error(f"--confirmed entry {entry!r} is no <number>@<full sha>")
        pairs.add((int(match.group(1)), match.group(2)))
    return frozenset(pairs)


def run_sweep(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if not args.author or not args.collector:
        parser.error("--sweep needs --author and --collector")
    token = os.environ.get(RUNS_ENV)
    if not token:
        parser.error(f"--sweep needs {RUNS_ENV}, a token that may read Actions")
    if not args.dry_run and args.confirmed is None:
        parser.error("--sweep without --dry-run needs --confirmed")
    run = Sweep(
        gh=merge_github.run_gh,
        runs_gh=merge_github.token_gh(token),
        repo=args.repo,
        author=args.author,
        collector=args.collector,
        base_merge=args.base_merge,
        confirmed=None if args.dry_run else parse_confirmed(parser, args.confirmed),
        dry_run=args.dry_run,
    )
    closed = sweep(run)
    if args.dry_run:
        print("CONFIRMED=" + ",".join(f"{n}@{sha}" for n, sha in closed.items()))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "After an update pull request merged, close the older open pull "
            "requests of its update stream that now conflict with the base. "
            "With --sweep, close the older pull requests of every stream and "
            "base whose CI failed entirely and whose files the newest one "
            f"covers; workflow runs are read with the {RUNS_ENV} token."
        )
    )
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--pr", type=int, help="The merged pull request")
    parser.add_argument("--sweep", action="store_true", help="Sweep every stream")
    parser.add_argument("--author", help="Login of the updater app, with --sweep")
    parser.add_argument("--collector", help="Login the comments appear under")
    parser.add_argument(
        "--base-merge",
        action="store_true",
        help="With --sweep: the lagging-base repair is enabled",
    )
    parser.add_argument(
        "--confirmed",
        help="With --sweep and without --dry-run: 'any' or <number>@<sha>,...",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="With --sweep: print only"
    )
    args = parser.parse_args(argv)
    if args.sweep:
        run_sweep(parser, args)
    elif args.pr is None:
        parser.error("--pr is required without --sweep")
    else:
        supersede(merge_github.run_gh, args.repo, args.pr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
