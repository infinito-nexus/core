#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from cli.contributing.update.merge import github as merge_github

from . import github

if TYPE_CHECKING:
    from collections.abc import Sequence

    from cli.contributing.update.merge.github import Gh

_SHA = re.compile(r"[0-9a-f]{40}")

SKIP = "skip"
UPDATE = "update"
MANUAL = "manual"
MERGED = "merged"
CONFLICT = "conflict"
STALE = "stale"

BODIES = {
    MERGED: (
        "🔀 Merged `{ref}` at {sha} into this branch automatically. "
        "CI restarts on the new head."
    ),
    CONFLICT: (
        "⚠️ `{ref}` at {sha} is not merged into this branch and conflicts with it. "
        "Please merge `{ref}` manually."
    ),
    MANUAL: (
        "⚠️ `{ref}` at {sha} is not merged into this branch. "
        "Please merge `{ref}` manually."
    ),
}


class Verdict(NamedTuple):
    action: str
    reason: str
    pr: dict[str, Any] | None = None
    base_sha: str = ""


def inspect(gh: Gh, repo: str, sha: str, run_id: int) -> Verdict:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        sha: the head commit the run tested.
        run_id: the failed run.

    Returns:
        ``UPDATE`` when the run failed on ``MAIN_MERGED_STEP``, *sha* is still
        the head of exactly one open pull request of this repository, that
        pull request is no draft, targets the default branch and its head
        still lags that base; ``MANUAL`` when the same holds for a draft, a
        fork or another base; ``SKIP`` otherwise, with the reason.
    """
    if github.MAIN_MERGED_STEP not in github.failed_steps(gh, repo, run_id):
        return Verdict(SKIP, f"run {run_id} did not fail on the base merge assertion")
    prs = merge_github.open_pull_requests(gh, repo, sha)
    if len(prs) != 1:
        return Verdict(SKIP, f"{len(prs)} open pull requests have head {sha}, not one")
    pr = prs[0]
    base_ref = pr["base"]["ref"]
    count, base_sha = github.behind(gh, repo, base_ref, sha)
    if count == 0:
        return Verdict(SKIP, f"{base_ref} at {base_sha} is merged already", pr)
    if pr["draft"]:
        return Verdict(MANUAL, "it is a draft", pr, base_sha)
    head_repo = (pr["head"].get("repo") or {}).get("full_name")
    if head_repo != repo:
        return Verdict(MANUAL, f"its head lives in {head_repo}", pr, base_sha)
    default_branch = pr["base"]["repo"]["default_branch"]
    if base_ref != default_branch:
        return Verdict(
            MANUAL, f"it targets {base_ref}, not {default_branch}", pr, base_sha
        )
    return Verdict(UPDATE, f"it lags {base_ref} by {count} commit(s)", pr, base_sha)


def update(gh: Gh, repo: str, number: int, sha: str) -> str:
    """
    Returns:
        ``MERGED`` once the head moved past *sha* after GitHub accepted the
        merge; ``STALE`` when the pull request no longer targets the default
        branch right before the merge, which then is not requested, when it
        closed or when a refused merge found it moved past *sha* meanwhile;
        ``CONFLICT`` when GitHub reports it unmergeable; ``MANUAL`` when the
        merge failed for any other reason or the head did not move within the
        polling window.
    """
    if not github.targets_default_branch(github.pull_request(gh, repo, number)):
        return STALE
    try:
        github.update_branch(gh, repo, number, sha)
    except subprocess.CalledProcessError as error:
        print((error.stderr or b"").decode("utf-8", errors="replace"), file=sys.stderr)
        pr = github.settled_pull_request(gh, repo, number)
        if pr["state"] != "open" or pr["head"]["sha"] != sha:
            return STALE
        if pr["mergeable"] is False:
            return CONFLICT
        return MANUAL
    pr = github.moved_pull_request(gh, repo, number, sha)
    if pr["state"] != "open":
        return STALE
    if pr["head"]["sha"] == sha:
        return MANUAL
    return MERGED


def _write(output: Path, fields: dict[str, Any]) -> None:
    with output.open("a", encoding="utf-8") as handle:
        for key, value in fields.items():
            handle.write(f"{key}={value}\n")


def _sha(parser: argparse.ArgumentParser, flag: str, value: str) -> None:
    if not _SHA.fullmatch(value):
        parser.error(f"{flag} is no full commit SHA: {value!r}")


def _run_inspect(args: argparse.Namespace) -> int:
    verdict = inspect(merge_github.run_gh, args.repo, args.sha, args.run_id)
    label = f"#{verdict.pr['number']}" if verdict.pr is not None else args.sha
    print(f"{label}: {verdict.action}, {verdict.reason}.")
    fields: dict[str, Any] = {"action": verdict.action}
    if verdict.action != SKIP:
        fields.update(
            pr=verdict.pr["number"],
            sha=args.sha,
            base_ref=verdict.pr["base"]["ref"],
            base_sha=verdict.base_sha,
        )
    if verdict.action == MANUAL:
        fields["kind"] = MANUAL
    _write(args.output, fields)
    return 0


def _run_update(args: argparse.Namespace) -> int:
    outcome = update(merge_github.run_gh, args.repo, args.pr, args.sha)
    print(f"#{args.pr}: {outcome}.")
    if outcome != STALE:
        _write(args.output, {"kind": outcome})
    return 1 if outcome == MANUAL else 0


def _run_comment(args: argparse.Namespace) -> int:
    body = BODIES[args.kind].format(ref=args.base_ref, sha=args.base_sha)
    github.upsert_comment(merge_github.run_gh, args.repo, args.pr, github.MARKER, body)
    print(f"#{args.pr}: {args.kind} comment written.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Merge the base branch into a pull request whose validation failed "
            "because it lags its base, or tell the pull request to merge it."
        )
    )
    parser.add_argument("--repo", required=True, help="owner/name")
    commands = parser.add_subparsers(dest="command", required=True)

    inspect_cmd = commands.add_parser("inspect", help="Judge a failed CI run")
    inspect_cmd.add_argument("--sha", required=True, help="Head commit the run tested")
    inspect_cmd.add_argument("--run-id", required=True, type=int, help="Failed run id")
    inspect_cmd.add_argument(
        "--output", required=True, type=Path, help="Step output file to append to"
    )

    update_cmd = commands.add_parser("update", help="Merge the base into the head")
    update_cmd.add_argument("--pr", required=True, type=int, help="Pull request")
    update_cmd.add_argument("--sha", required=True, help="Head the merge must find")
    update_cmd.add_argument(
        "--output", required=True, type=Path, help="Step output file to append to"
    )

    comment_cmd = commands.add_parser("comment", help="Write the sticky comment")
    comment_cmd.add_argument("--pr", required=True, type=int, help="Pull request")
    comment_cmd.add_argument("--kind", required=True, choices=sorted(BODIES))
    comment_cmd.add_argument("--base-ref", required=True, help="Base branch name")
    comment_cmd.add_argument("--base-sha", required=True, help="Base tip judged")

    args = parser.parse_args(argv)
    if args.command == "comment":
        _sha(parser, "--base-sha", args.base_sha)
        return _run_comment(args)
    _sha(parser, "--sha", args.sha)
    if args.command == "inspect":
        return _run_inspect(args)
    return _run_update(args)


if __name__ == "__main__":
    raise SystemExit(main())
