#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import gate, github, rules

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .github import Gh
    from .rules import Rule

_SHA = re.compile(r"[0-9a-f]{40}")
CONFIGURATION_DOC = "docs/contributing/tools/github/actions/configuration.md"
CONFIGURATION_ANCHOR = "ci_auto_merge_rules-"


def evaluate(
    gh: Gh,
    repo: str,
    sha: str,
    run_id: int,
    own_run_id: int,
    base: str,
    fast_lane: tuple[Rule, ...],
) -> tuple[dict[str, Any] | None, list[str], Rule | None]:
    """Judge the update pull request whose CI run *run_id* went green on *sha*.

    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        sha: the head commit the run tested.
        run_id: the green ``🔀 Pull Request`` run of that commit.
        own_run_id: the run deciding the merge.
        base: the branch an update pull request must target.
        fast_lane: the ``CI_AUTO_MERGE_RULES`` rules; a pull request matching
            one needs no deploy proof of its changed roles.

    Returns:
        the pull request, ``None`` unless exactly one open pull request has
        that head; the reasons refusing the merge, empty when it may merge;
        and the fast-lane rule it matched, ``None`` when it took the deploy
        proof. The stages run in order and stop at the first that refuses:
        pull request, pushes, merge commits, checks, deployed roles.
    """
    prs = github.open_pull_requests(gh, repo, sha)
    if len(prs) != 1:
        return None, [f"{len(prs)} open pull requests have head {sha}, not one"], None
    pr = prs[0]
    refusals = gate.pull_request_refusals(pr, repo, base)
    if refusals:
        return pr, refusals, None
    pushes = github.pushes(gh, repo, pr["head"]["ref"])
    refusals = gate.push_refusals(pushes, pr["user"]["login"], sha)
    if refusals:
        return pr, refusals, None
    refusals = gate.ancestry_refusals(
        github.commits_ahead(gh, repo, base, sha), sha, base
    )
    if refusals:
        return pr, refusals, None
    refusals = gate.check_refusals(
        github.check_runs(gh, repo, sha), github.statuses(gh, repo, sha), own_run_id
    )
    if refusals:
        return pr, refusals, None
    rule = rules.matching(fast_lane, pr)
    if rule is not None:
        return pr, [], rule
    changed = gate.changed_roles(github.changed_paths(gh, repo, pr["number"]))
    csv_texts = github.role_runtime_csvs(gh, repo, run_id) if changed else []
    return pr, gate.role_refusals(changed, csv_texts), None


def merge_comment(repo: str, sha: str, rule: Rule | None) -> str:
    """The comment the merger leaves on a pull request it merged.

    Args:
        repo: ``owner/name`` whose configuration document the comment links.
        sha: the tested head commit that was merged.
        rule: the fast-lane rule the pull request matched, ``None`` when it
            merged on the deploy proof.

    Returns:
        markdown naming the merged commit, why it merged and where the
        behaviour is configured.
    """
    if rule is None:
        why = (
            "every check on the head is green and CI deployed every role "
            "this pull request changes."
        )
    else:
        why = (
            f"it matches the `{rules.RULES_VARIABLE}` fast-lane rule for "
            f"{rule.describe()}, which waives the deploy proof of the roles "
            "it changes. Every check on the head is green. The push run on "
            "the default branch deploys the change only while `CI_RUN_ON_MAIN` "
            "is `true`."
        )
    return (
        f"🔀 Merged automatically at {sha}.\n\n"
        f"**Why:** {why}\n\n"
        f"**Configured in:** [{CONFIGURATION_DOC}]"
        f"(https://github.com/{repo}/blob/HEAD/{CONFIGURATION_DOC}#{CONFIGURATION_ANCHOR})\n"
    )


def _fast_lane(value: str) -> tuple[Rule, ...]:
    """
    Args:
        value: the ``CI_AUTO_MERGE_RULES`` JSON.

    Returns:
        The parsed fast-lane rules.

    Raises:
        argparse.ArgumentTypeError: the value is no valid rule list.
    """
    try:
        return rules.parsed(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Decide whether an update pull request merges itself: a bot opened "
            "it, it carries the update label, every check on its head is green "
            "and CI deployed every role it changes, or it matches a fast-lane "
            "rule."
        )
    )
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--sha", required=True, help="Head commit the CI run tested")
    parser.add_argument("--run-id", required=True, type=int, help="Green CI run id")
    parser.add_argument(
        "--own-run-id", required=True, type=int, help="Run id deciding the merge"
    )
    parser.add_argument("--base", required=True, help="Branch the PR must target")
    parser.add_argument(
        "--rules",
        required=True,
        type=_fast_lane,
        help=f"Value of {rules.RULES_VARIABLE}; empty declares no fast lane",
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="File the merge, pr and sha step outputs are appended to",
    )
    parser.add_argument(
        "--comment",
        required=True,
        type=Path,
        help="File the merge comment is written to when the PR merges",
    )
    args = parser.parse_args(argv)
    if not _SHA.fullmatch(args.sha):
        parser.error(f"--sha is no full commit SHA: {args.sha!r}")
    pr, refusals, rule = evaluate(
        github.run_gh,
        args.repo,
        args.sha,
        args.run_id,
        args.own_run_id,
        args.base,
        args.rules,
    )
    merge = pr is not None and not refusals
    label = f"#{pr['number']}" if pr is not None else args.sha
    if merge and rule is not None:
        print(f"{label} merges on the fast lane: {rule.describe()}.")
    elif merge:
        print(f"{label} merges: checks green, every changed role deployed.")
    else:
        print(f"{label} stays open for a manual merge:")
        for reason in refusals:
            print(f"- {reason}")
    if merge:
        args.comment.write_text(
            merge_comment(args.repo, args.sha, rule), encoding="utf-8"
        )
    with args.output.open("a", encoding="utf-8") as handle:
        handle.write(f"merge={'true' if merge else 'false'}\n")
        if merge:
            handle.write(f"pr={pr['number']}\nsha={args.sha}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
