"""Decide whether an update pull request has earned an automatic merge.

Each check returns the reasons that refuse the merge; an empty list passes it.
"""

from __future__ import annotations

import csv
import io
import re
from typing import TYPE_CHECKING, Any

from cli.contributing.update.label import UPDATE
from utils.tests.layout import is_static_test_path

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

BOT_BRANCH_PREFIXES = {
    "infinito-nexus-updater[bot]": "update/",
    "dependabot[bot]": "dependabot/",
}
GREEN_CONCLUSIONS = frozenset({"success", "skipped", "neutral"})
ROLE_COLUMN = "role"
_ROLE_PATH = re.compile(r"^roles/(?P<role>[^/]+)/")


def pull_request_refusals(pr: Mapping[str, Any], repo: str, base: str) -> list[str]:
    """Why *pr* is no update pull request a bot may merge.

    Args:
        pr: the pull request as the REST API returns it.
        repo: ``owner/name`` the head branch must live in.
        base: the branch the pull request must target.

    Returns:
        one line per unmet condition: an author outside the update bots, a
        head branch outside that bot's prefix or repository, a draft, another
        base branch, a missing ``update`` label.
    """
    refusals: list[str] = []
    author = pr["user"]["login"]
    head = pr["head"]["ref"]
    prefix = BOT_BRANCH_PREFIXES.get(author)
    if prefix is None:
        refusals.append(f"author {author} is no update bot")
    elif not head.startswith(prefix):
        refusals.append(f"branch {head} lacks the {prefix} prefix of {author}")
    head_repo = pr["head"]["repo"]
    if head_repo is None or head_repo["full_name"] != repo:
        refusals.append(f"head branch {head} lives outside {repo}")
    if pr["draft"]:
        refusals.append("pull request is a draft")
    if pr["base"]["ref"] != base:
        refusals.append(f"base branch is {pr['base']['ref']}, not {base}")
    if UPDATE.name not in {label["name"] for label in pr["labels"]}:
        refusals.append(f"label {UPDATE.name} is missing")
    return refusals


def push_refusals(
    pushes: Iterable[Mapping[str, Any]], author: str, sha: str
) -> list[str]:
    """Why the head branch does not hold the work of *author* alone.

    Args:
        pushes: every recorded push to the head branch, each with
            ``activity_type``, ``actor`` and ``after``.
        author: the update bot that opened the pull request.
        sha: the head commit the merge would take.

    Returns:
        one line per other account that pushed to the branch, one when the
        record does not reach back to the creation of the branch, and one when
        no recorded push put *sha* there.
    """
    recorded = list(pushes)
    refusals = sorted(
        {
            f"{push['actor']} pushed to the branch of {author}"
            for push in recorded
            if push["actor"] != author
        }
    )
    if "branch_creation" not in {push["activity_type"] for push in recorded}:
        refusals.append("the creation of the branch is not recorded")
    if sha not in {push["after"] for push in recorded}:
        refusals.append(f"no recorded push put {sha} on the branch")
    return refusals


def ancestry_refusals(
    commits: Iterable[Mapping[str, Any]], sha: str, base: str
) -> list[str]:
    """Why the merge commits of the head branch bring in more than *base*.

    Args:
        commits: every commit *sha* has and *base* lacks, each with ``sha``,
            ``parents`` in order and ``total``, the number of such commits.
        sha: the head commit the merge would take.
        base: the branch the pull request must target.

    Returns:
        one line when the commits are not listed completely, otherwise one
        line per parent after the first of a merge commit that *base* does
        not hold.
    """
    listed = {commit["sha"]: commit for commit in commits}
    if sha not in listed or len(listed) != listed[sha]["total"]:
        return [f"the commits {sha} adds to {base} are not listed completely"]
    return [
        f"merge commit {commit['sha']} brings in {parent}, no commit of {base}"
        for commit in listed.values()
        for parent in commit["parents"][1:]
        if parent in listed
    ]


def check_refusals(
    check_runs: Iterable[Mapping[str, Any]],
    statuses: Iterable[Mapping[str, Any]],
    own_run_id: int,
) -> list[str]:
    """Why the checks on the head commit are not all green.

    Args:
        check_runs: the commit's latest check runs, each with ``name``,
            ``status``, ``conclusion`` and ``details_url``.
        statuses: the commit's latest status per context, each with
            ``context`` and ``state``.
        own_run_id: the run deciding the merge; its own check runs are still
            in progress and do not count.

    Returns:
        one line per check run without a conclusion or with one other than
        success, skipped or neutral, one per status that is not success, and
        one when no check run is left to judge.
    """
    own = f"/actions/runs/{own_run_id}/"
    refusals: list[str] = []
    judged = 0
    for run in check_runs:
        if own in (run["details_url"] or ""):
            continue
        judged += 1
        if run["conclusion"] is None:
            refusals.append(f"check {run['name']} is {run['status']}")
        elif run["conclusion"] not in GREEN_CONCLUSIONS:
            refusals.append(f"check {run['name']} concluded {run['conclusion']}")
    if not judged:
        refusals.append("no check run on the head commit")
    refusals.extend(
        f"status {status['context']} is {status['state']}"
        for status in statuses
        if status["state"] != "success"
    )
    return refusals


def changed_roles(paths: Iterable[str]) -> set[str]:
    """The roles whose files *paths* touch.

    Args:
        paths: repository-relative paths, old names of renamed files included.

    Returns:
        ``<name>`` of every ``roles/<name>/...`` path a deploy reads.
    """
    return {
        match["role"]
        for path in paths
        if (match := _ROLE_PATH.match(path)) and not is_static_test_path(path)
    }


def deployed_roles(csv_texts: Iterable[str]) -> set[str]:
    """The roles the deploy rows ran, read from ``role-runtimes-*`` CSVs.

    The CSVs come out of a pull request's CI run, so they are parsed as data
    and their values only ever compared, never executed or used as paths.

    Args:
        csv_texts: the text of each CSV ``cli.meta.ci.roles.runtime`` wrote.

    Returns:
        every non-empty value of the ``role`` column, dependencies included.
    """
    roles: set[str] = set()
    for text in csv_texts:
        for row in csv.DictReader(io.StringIO(text)):
            role = (row.get(ROLE_COLUMN) or "").strip()
            if role:
                roles.add(role)
    return roles


def role_refusals(changed: set[str], csv_texts: list[str]) -> list[str]:
    """Why the deploy rows do not prove every changed role.

    Args:
        changed: the roles the pull request changes.
        csv_texts: the ``role-runtimes-*`` CSVs of the pull request's CI run.

    Returns:
        nothing when no role changed; one line when no CSV was uploaded,
        since an upload that found no file is silent; otherwise one line per
        changed role no deploy row ran.
    """
    if not changed:
        return []
    if not csv_texts:
        return [f"no role-runtimes artifact proves {', '.join(sorted(changed))}"]
    deployed = deployed_roles(csv_texts)
    return [
        f"role {role} changed, but no deploy row ran it"
        for role in sorted(changed - deployed)
    ]
