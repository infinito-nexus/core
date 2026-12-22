#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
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
CI_WORKFLOW = ".github/workflows/entry-pr-change-orchestrate.yml"
FAILED_CONCLUSIONS = frozenset({"failure", "cancelled", "timed_out"})
NOTE_MARKER = "<!-- infinito-nexus:update-gc:foreign:{older} -->"
SWEEP_BODY = (
    "🧹 Closed automatically: #{newest} is the newest pull request of the update "
    "stream `{stream}` and changes the same files, and every CI run of this pull "
    "request's head commit failed or was cancelled."
)
NOTE_BODY = (
    "{marker}\n"
    "🧹 #{older} is an older pull request of the update stream `{stream}` that "
    "this one supersedes, but it carries commits the updater did not author, so "
    "it stays open. Review these commits and close it by hand or carry them over:\n"
    "{commits}"
)


@dataclass(frozen=True)
class Note:
    """
    Args:
        newest: the pull request that gets the note.
        older: the pull request that carries the foreign commits.
        stream: their update stream.
        commits: the foreign commit lines.
    """

    newest: int
    older: int
    stream: str
    commits: list[str]


@dataclass(frozen=True)
class Newest:
    """
    Args:
        number: the newest pull request of an update stream.
        stream: the update stream.
        paths: the files it changes.
    """

    number: int
    stream: str
    paths: set[str]


@dataclass(frozen=True)
class Sweep:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        author: the login of the updater app.
        dry_run: print what would happen and change nothing.
    """

    gh: Gh
    repo: str
    author: str
    dry_run: bool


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


def comment_and_close(gh: Gh, repo: str, number: int, body: str) -> None:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        number: the pull request to close.
        body: the comment that explains why.
    """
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


def streams(
    open_prs: list[dict[str, Any]], repo: str, author: str
) -> dict[str, list[dict[str, Any]]]:
    """
    Args:
        open_prs: the open pull requests of the repository.
        repo: ``owner/name``.
        author: the login of the updater app.

    Returns:
        the updater's open pull requests from this repository, grouped by
        update stream and sorted oldest first; streams of one pull request
        are left out.
    """
    grouped: dict[str, list[dict[str, Any]]] = {}
    for pr in open_prs:
        key = stream(pr["head"]["ref"])
        if (
            key is not None
            and pr["user"]["login"] == author
            and (pr["head"].get("repo") or {}).get("full_name") == repo
        ):
            grouped.setdefault(key, []).append(pr)
    return {
        key: sorted(prs, key=lambda pr: pr["number"])
        for key, prs in grouped.items()
        if len(prs) > 1
    }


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


def only_failed_runs(gh: Gh, repo: str, sha: str) -> bool:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        sha: a pull request's head commit.

    Returns:
        ``True`` when no workflow run of the commit is unfinished and the
        non-skipped runs of the pull request CI workflow exist and every one
        failed, was cancelled or timed out.
    """
    runs = merge_github.items(
        gh,
        f"repos/{repo}/actions/runs?head_sha={sha}&per_page=100",
        ".workflow_runs[] | {status, conclusion, path}",
    )
    if any(run["status"] != "completed" for run in runs):
        return False
    ci = [
        run
        for run in runs
        if run["path"] == CI_WORKFLOW and run["conclusion"] != "skipped"
    ]
    return bool(ci) and all(run["conclusion"] in FAILED_CONCLUSIONS for run in ci)


def noted(gh: Gh, repo: str, note: Note) -> bool:
    marker = NOTE_MARKER.format(older=note.older)
    return any(
        marker in comment["body"]
        for comment in merge_github.items(
            gh,
            f"repos/{repo}/issues/{note.newest}/comments?per_page=100",
            ".[] | {body}",
        )
    )


def post_note(gh: Gh, repo: str, note: Note, dry_run: bool) -> None:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        note: what to tell the newest pull request about the older one.
        dry_run: print what would happen and change nothing.
    """
    if noted(gh, repo, note):
        print(f"#{note.older} stays open: foreign commits, already noted.")
    elif dry_run:
        print(f"#{note.older} would be noted on #{note.newest}.")
    else:
        body = NOTE_BODY.format(
            marker=NOTE_MARKER.format(older=note.older),
            older=note.older,
            stream=note.stream,
            commits="\n".join(note.commits),
        )
        gh(
            [
                "api",
                "--method",
                "POST",
                f"repos/{repo}/issues/{note.newest}/comments",
                "-f",
                f"body={body}",
            ]
        )
        print(f"#{note.older} stays open: noted on #{note.newest}.")


def sweep(gh: Gh, repo: str, author: str, dry_run: bool) -> list[int]:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        author: the login of the updater app.
        dry_run: print what would happen and change nothing.

    Returns:
        the numbers of the pull requests it closed, or would close.
    """
    open_prs = merge_github.items(
        gh, f"repos/{repo}/pulls?state=open&per_page=100", ".[]"
    )
    run = Sweep(gh, repo, author, dry_run)
    closed: list[int] = []
    for key, prs in streams(open_prs, repo, author).items():
        newest = prs[-1]["number"]
        target = Newest(newest, key, paths(gh, repo, newest))
        closed.extend(
            older["number"]
            for older in prs[:-1]
            if sweep_older(run, target, older["number"])
        )
    return closed


def current_head(gh: Gh, repo: str, number: int) -> str | None:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        number: the pull request to look up afresh.

    Returns:
        its head commit right now, or ``None`` when it is no longer open.
    """
    pr = branch_github.pull_request(gh, repo, number)
    return pr["head"]["sha"] if pr["state"] == "open" else None


def head_moved(gh: Gh, repo: str, number: int, head: str) -> bool:
    """
    Args:
        gh: runs ``gh`` with the given arguments and returns its stdout.
        repo: ``owner/name``.
        number: the pull request about to be changed.
        head: the head commit its CI was checked against.

    Returns:
        ``True`` when it is no longer open at *head*; the reason is printed.
    """
    if current_head(gh, repo, number) == head:
        return False
    print(f"#{number} stays open: its head moved during the check.")
    return True


def sweep_older(run: Sweep, newest: Newest, number: int) -> bool:
    """
    Args:
        run: the sweep's client, repository, updater login and dry-run switch.
        newest: the newest pull request of the stream.
        number: the older pull request of the stream to judge.

    Returns:
        ``True`` when it was closed, or would be in a dry run.
    """
    gh, repo = run.gh, run.repo
    head = current_head(gh, repo, number)
    if head is None:
        print(f"#{number} stays open: it is no longer open.")
        return False
    if not paths(gh, repo, number) <= newest.paths:
        print(f"#{number} stays open: it changes files #{newest.number} does not.")
        return False
    if not only_failed_runs(gh, repo, head):
        print(f"#{number} stays open: its CI is not entirely failed.")
        return False
    extra = foreign_commits(gh, repo, number, run.author)
    if head_moved(gh, repo, number, head):
        return False
    if extra:
        note = Note(newest.number, number, newest.stream, extra)
        post_note(gh, repo, note, run.dry_run)
        return False
    if run.dry_run:
        print(f"#{number} would be closed: superseded by #{newest.number}.")
        return True
    body = SWEEP_BODY.format(newest=newest.number, stream=newest.stream)
    comment_and_close(gh, repo, number, body)
    print(f"#{number} closed: superseded by #{newest.number}.")
    return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "After an update pull request merged, close the older open pull "
            "requests of its update stream that now conflict with the base. "
            "With --sweep, close the older pull requests of every stream "
            "whose CI failed entirely and whose files the newest one covers."
        )
    )
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--pr", type=int, help="The merged pull request")
    parser.add_argument("--sweep", action="store_true", help="Sweep every stream")
    parser.add_argument("--author", help="Login of the updater app, with --sweep")
    parser.add_argument(
        "--dry-run", action="store_true", help="With --sweep: print only"
    )
    args = parser.parse_args(argv)
    if args.sweep:
        if not args.author:
            parser.error("--sweep needs --author")
        sweep(merge_github.run_gh, args.repo, args.author, args.dry_run)
    elif args.pr is None:
        parser.error("--pr is required without --sweep")
    else:
        supersede(merge_github.run_gh, args.repo, args.pr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
