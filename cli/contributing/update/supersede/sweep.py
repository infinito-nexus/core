from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from cli.contributing.update.branch import github as branch_github
from cli.contributing.update.merge import github as merge_github

from .pulls import (
    comment_and_close,
    failed_ci_runs,
    foreign_commits,
    from_repo,
    head_of,
    open_pull_request,
    paths,
    post_comment,
    stream,
)

if TYPE_CHECKING:
    from cli.contributing.update.merge.github import Gh

    from .pulls import PullRequest

NOTE_MARKER = "<!-- infinito-nexus:superseded:foreign:{older}@{head} -->"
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
        head: the head commit of *older* the note describes.
        stream: their update stream.
        commits: the foreign commit lines.
    """

    newest: int
    older: int
    head: str
    stream: str
    commits: list[str]


@dataclass(frozen=True)
class Newest:
    """
    Args:
        number: the newest pull request of an update stream.
        stream: the update stream.
        head: its head commit when the sweep read it.
        paths: the files it changes at *head*.
    """

    number: int
    stream: str
    head: str
    paths: set[str]


@dataclass(frozen=True)
class Sweep:
    """
    Args:
        gh: runs ``gh`` with the App token, which reads the pull requests
            and writes the comments and closes.
        runs_gh: runs ``gh`` with the token that may read workflow runs.
        repo: ``owner/name``.
        author: the login of the updater app.
        collector: the login the comments of *gh* appear under.
        base_merge: the lagging-base repair of
            ``entry-pr-red-base-merge.yml`` is enabled.
        confirmed: the ``(number, head)`` pairs a confirmed dry run listed,
            the only ones this run may close; ``None`` lets it close every
            eligible pull request.
        dry_run: print what would happen and change nothing.
    """

    gh: Gh
    runs_gh: Gh
    repo: str
    author: str
    collector: str
    base_merge: bool
    confirmed: frozenset[tuple[int, str]] | None
    dry_run: bool


def streams(
    open_prs: list[PullRequest], repo: str, author: str
) -> dict[tuple[str, str], list[PullRequest]]:
    """
    Args:
        open_prs: the open pull requests of the repository.
        repo: ``owner/name``.
        author: the login of the updater app.

    Returns:
        the updater's open pull requests from this repository, grouped by
        update stream and base branch and sorted oldest first; groups of one
        pull request are left out.
    """
    grouped: dict[tuple[str, str], list[PullRequest]] = {}
    for pr in open_prs:
        key = stream(pr["head"]["ref"])
        if key is not None and pr["user"]["login"] == author and from_repo(pr, repo):
            grouped.setdefault((key, pr["base"]["ref"]), []).append(pr)
    return {
        key: sorted(prs, key=lambda pr: pr["number"])
        for key, prs in grouped.items()
        if len(prs) > 1
    }


def repair_pending(run: Sweep, pr: PullRequest, run_ids: list[int]) -> bool:
    """
    Args:
        run: the sweep's clients, repository and switches.
        pr: the older pull request as GitHub serves it now.
        run_ids: its failed CI runs.

    Returns:
        ``True`` while the lagging-base repair may still act on *pr*: it is
        enabled, *pr* is no draft and not reported conflicting, a failed run
        failed on the base-merge assertion, and the head still lags its base.
    """
    if not run.base_merge or pr["draft"] or pr["mergeable"] is False:
        return False
    if not any(
        branch_github.MAIN_MERGED_STEP
        in branch_github.failed_steps(run.runs_gh, run.repo, run_id)
        for run_id in run_ids
    ):
        return False
    count, _ = branch_github.behind(
        run.gh, run.repo, pr["base"]["ref"], pr["head"]["sha"]
    )
    return count > 0


def noted(run: Sweep, note: Note) -> bool:
    marker = NOTE_MARKER.format(older=note.older, head=note.head)
    return any(
        comment["login"] == run.collector and marker in comment["body"]
        for comment in merge_github.items(
            run.gh,
            f"repos/{run.repo}/issues/{note.newest}/comments?per_page=100",
            ".[] | {body, login: .user.login}",
        )
    )


def post_note(run: Sweep, note: Note) -> None:
    """
    Args:
        run: the sweep's clients, repository and switches.
        note: what to tell the newest pull request about the older one.
    """
    if noted(run, note):
        print(f"#{note.older} stays open: foreign commits, already noted.")
    elif run.dry_run:
        print(f"#{note.older} would be noted on #{note.newest}.")
    else:
        body = NOTE_BODY.format(
            marker=NOTE_MARKER.format(older=note.older, head=note.head),
            older=note.older,
            stream=note.stream,
            commits="\n".join(note.commits),
        )
        post_comment(run.gh, run.repo, note.newest, body)
        print(f"#{note.older} stays open: noted on #{note.newest}.")


def sweep(run: Sweep) -> dict[int, str]:
    """
    Args:
        run: the sweep's clients, repository and switches.

    Returns:
        the pull requests it closed, or would close, each with the head
        commit it was judged at.
    """
    open_prs = merge_github.items(
        run.gh, f"repos/{run.repo}/pulls?state=open&per_page=100", ".[]"
    )
    closed: dict[int, str] = {}
    for (key, _base), prs in streams(open_prs, run.repo, run.author).items():
        number = prs[-1]["number"]
        head = head_of(run.gh, run.repo, number)
        if head is None:
            print(f"#{number} is no longer open; its stream waits for the next run.")
            continue
        newest = Newest(number, key, head, paths(run.gh, run.repo, number))
        for older in prs[:-1]:
            judged = sweep_older(run, newest, older["number"])
            if judged is not None:
                closed[older["number"]] = judged
    return closed


def still_current(run: Sweep, newest: Newest, number: int, head: str) -> bool:
    """
    Args:
        run: the sweep's clients, repository and switches.
        newest: the newest pull request of the stream as the sweep judged it.
        number: the older pull request about to be changed.
        head: the head commit it was judged at.

    Returns:
        ``True`` when, read afresh, the older pull request is open at *head*
        with its CI still entirely failed, and the newest one is open at the
        head whose files were compared; otherwise the reason is printed.
    """
    if head_of(run.gh, run.repo, number) != head:
        print(f"#{number} stays open: its head moved during the check.")
        return False
    if not failed_ci_runs(run.runs_gh, run.repo, head):
        print(f"#{number} stays open: its CI changed during the check.")
        return False
    if head_of(run.gh, run.repo, newest.number) != newest.head:
        print(f"#{number} stays open: #{newest.number} moved or closed meanwhile.")
        return False
    return True


def on_confirmed_list(run: Sweep, number: int, head: str) -> bool:
    if run.confirmed is None or (number, head) in run.confirmed:
        return True
    print(f"#{number} stays open: not on the confirmed list at {head}.")
    return False


def sweep_older(run: Sweep, newest: Newest, number: int) -> str | None:
    """
    Args:
        run: the sweep's clients, repository and switches.
        newest: the newest pull request of the stream.
        number: the older pull request of the stream to judge.

    Returns:
        the head commit it was closed at, or would be in a dry run; ``None``
        when it stays open.
    """
    gh, repo = run.gh, run.repo
    pr = open_pull_request(gh, repo, number)
    if pr is None:
        print(f"#{number} stays open: it is no longer open.")
        return None
    head = pr["head"]["sha"]
    if not paths(gh, repo, number) <= newest.paths:
        print(f"#{number} stays open: it changes files #{newest.number} does not.")
        return None
    run_ids = failed_ci_runs(run.runs_gh, repo, head)
    if not run_ids:
        print(f"#{number} stays open: its CI is not entirely failed.")
        return None
    if repair_pending(run, pr, run_ids):
        print(f"#{number} stays open: the lagging-base repair may still merge.")
        return None
    extra = foreign_commits(gh, repo, number, run.author)
    if not still_current(run, newest, number, head):
        return None
    if extra:
        post_note(run, Note(newest.number, number, head, newest.stream, extra))
        return None
    if not on_confirmed_list(run, number, head):
        return None
    if run.dry_run:
        print(f"#{number} would be closed at {head}: superseded by #{newest.number}.")
        return head
    body = SWEEP_BODY.format(newest=newest.number, stream=newest.stream)
    comment_and_close(gh, repo, number, body)
    print(f"#{number} closed: superseded by #{newest.number}.")
    return head
