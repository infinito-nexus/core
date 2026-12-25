from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Any

from cli.contributing.update.branch import github as branch
from cli.contributing.update.merge.gate import changed_roles
from utils.github.role_proof.model import valid_role
from utils.github.role_proof.verdict import Report, verdicts
from utils.roles.categories import FILE_META_CATEGORIES

if TYPE_CHECKING:
    from collections.abc import Callable

    from utils.github.role_proof.run import Run
    from utils.github.role_proof.verdict import Installation

MARKER = "<!-- infinito-nexus:role-proof -->"
STATUS_CONTEXT = "role-proof"
PENDING = "pending"
SUCCESS = "success"
FAILURE = "failure"
_ROLES = "roles/"


class MovedError(RuntimeError):
    pass


def numbers(run: Run) -> list[int]:
    """
    Returns:
        the open pull requests that would merge exactly the tested commit from
        a branch of the same repository into the base of the run.
    """
    found = run.listed(
        f"commits/{run.commit}/pulls?per_page=100", ".[] | {number, state, head, base}"
    )
    return [pr["number"] for pr in found if _merges(run, pr)]


def _merges(run: Run, pr: dict[str, Any]) -> bool:
    source = pr["head"]["repo"]
    return (
        pr["state"] == "open"
        and pr["head"]["sha"] == run.commit
        and pr["base"]["ref"] == run.base
        and source is not None
        and source["full_name"] == run.repo
    )


def judged(
    run: Run,
    number: int,
    rows: tuple[Installation, ...],
    held: frozenset[str],
    needs_own_test: Callable[..., bool],
) -> Report:
    """
    Args:
        run: the finished run.
        number: the pull request.
        rows: every deploy row of the run.
        held: the roles the tested commit holds.
        needs_own_test: takes a role and ``new_categories`` and says whether a
            row that merely ran the role is no proof.

    Raises:
        MovedError: the list of files may belong to another commit or base.
    """
    files = run.listed(
        f"pulls/{number}/files?per_page=100", ".[] | {filename, previous_filename}"
    )
    pr = branch.pull_request(run.gh, run.repo, number)
    if not _merges(run, pr):
        raise MovedError(f"pull request {number} changed while it was judged")
    paths = [path for file in files for path in file.values() if path]
    touched = changed_roles(paths) | _links(paths)
    needed = partial(needs_own_test, new_categories=FILE_META_CATEGORIES in paths)
    return Report(
        commit=run.commit,
        roles=verdicts(touched & held, rows, needed),
        removed=tuple(sorted(touched - held)),
        installations=rows,
        complete=len(files) == pr["changed_files"],
    )


def _links(paths: list[str]) -> set[str]:
    """
    Returns:
        the roles whose folder is a link, which git lists as a path of its own.
    """
    names = {path.removeprefix(_ROLES) for path in paths if path.startswith(_ROLES)}
    return set(filter(valid_role, names))


def comment(run: Run, number: int, body: str) -> None:
    earlier = [
        found["id"]
        for found in run.listed(
            f"issues/{number}/comments?per_page=100",
            ".[] | {id, body, login: .user.login}",
        )
        if found["login"] == branch.COMMENT_AUTHOR and found["body"].startswith(MARKER)
    ]
    method, path = (
        ("PATCH", f"issues/comments/{earlier[0]}")
        if earlier
        else ("POST", f"issues/{number}/comments")
    )
    _write(run, method, path, {"body": f"{MARKER}\n{body}"})


def status(run: Run, state: str, text: str) -> None:
    fields = {
        "state": state,
        "context": STATUS_CONTEXT,
        "description": text,
        "target_url": run.url,
    }
    _write(run, "POST", f"statuses/{run.commit}", fields)


def _write(run: Run, method: str, path: str, fields: dict[str, str]) -> None:
    given = [part for name, text in fields.items() for part in ("-f", f"{name}={text}")]
    run.gh(["api", "--method", method, f"repos/{run.repo}/{path}", *given])
