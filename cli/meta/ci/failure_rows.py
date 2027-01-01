from __future__ import annotations

import re
from itertools import product
from typing import NamedTuple

from utils.github.variant import axes
from utils.github.variant.parts import ALL_PARTS, WHOLE
from utils.github.variant.topology import TOPOLOGIES
from utils.networks.reachability import CLEARNET
from utils.roles.display import display_names

RED = ("failure", "timed_out")
_HEAD = "Role **"
_REPORT = re.compile(
    r"Role \*\*(?P<role>[a-z0-9-]+)\*\* failed on `main`\.\n\n"
    r"Run: (?P<run_url>\S+)\n\n"
    r"Failed deploys:\n(?P<rows>.+?)\n\n"
    r"Download the artifacts from the run page above\.\n",
    re.DOTALL,
)
_ROW = re.compile(
    r"- `(?P<mode>[a-z]+)`"
    r"(?: variant `(?P<variant>[0-9-]+)`)?"
    r"(?: on a `(?P<network>[a-z]+)` node)?"
    r"(?: on `(?P<distro>[a-z0-9]+)`)?"
    r"(?:/`(?P<filesystem>[a-z0-9]+)`)?"
    r"(?: \[`(?P<architecture>[a-z0-9]+)`\])?"
    r" — artifact `[a-z0-9-]+`"
)


class Failure(NamedTuple):
    mode: str
    variant: str
    network: str
    distro: str
    filesystem: str
    architecture: str
    vpn: bool = False
    db_topology: str = ""
    migration: bool = False
    part: str = ""


class Report(NamedTuple):
    role: str
    run_url: str
    failures: list[Failure]


class Deploy(NamedTuple):
    """
    Args:
        run: id of the run the job belongs to.
        role: role the job deployed.
        row: the combination it deployed.
        conclusion: how GitHub says the job ended; None while it runs.
        url: page of the job.
    """

    run: int
    role: str
    row: Failure
    conclusion: str | None
    url: str


def deploy_row(job: dict) -> tuple[str, Failure] | None:
    """
    Args:
        job: one job of a run's job list.

    Returns:
        The role and the combination a deploy job ran, None for any other job.
    """
    label = axes.parse_label(str(job.get("name", "")))
    role = None if label is None else display_names().decode(label.name)
    if role is None:
        return None
    return role, Failure(
        label.mode,
        label.variant.replace(",", "-"),
        label.network,
        label.distro,
        label.filesystem,
        label.architecture,
        label.vpn,
        label.db_topology,
        label.migration,
        label.part,
    )


def deploys(run: int, jobs: list[dict]) -> list[Deploy]:
    """
    Args:
        run: id of the run.
        jobs: its job list.

    Returns:
        The deploy jobs among *jobs*.
    """
    return [
        Deploy(run, *row, job["conclusion"], job["html_url"])
        for job in jobs
        if (row := deploy_row(job)) is not None
    ]


def artifact_name(role: str, failure: Failure) -> str:
    """The rescue-diagnostics artifact one deploy job uploads.

    The slug comes from :func:`axes.artifact_slug`, the same call the matrix
    entry carries into the workflow, so the name this looks for and the name
    CI uploads cannot drift apart.
    """
    return "rescue-diagnostics-" + axes.artifact_slug(
        failure.mode,
        role,
        failure.variant,
        failure.network,
        failure.distro,
        failure.filesystem,
        failure.architecture,
        failure.vpn,
        failure.migration,
        failure.part,
        failure.db_topology,
    )


def issue_row(role: str, failure: Failure) -> str:
    """
    Args:
        role: role the deploy job ran.
        failure: the combination it ran.

    Returns:
        The line of a report that names this deploy.
    """
    return (
        f"- `{failure.mode}`"
        + (f" variant `{failure.variant}`" if failure.variant else "")
        + (f" on a `{failure.network}` node" if failure.network != CLEARNET else "")
        + (f" on `{failure.distro}`" if failure.distro else "")
        + (f"/`{failure.filesystem}`" if failure.filesystem else "")
        + (f" [`{failure.architecture}`]" if failure.architecture else "")
        + f" — artifact `{artifact_name(role, failure)}`"
    )


def read_row(role: str, line: str) -> Failure:
    """
    Args:
        role: role the report is about.
        line: one line issue_row() wrote for that role.

    Returns:
        The combination *line* names. A line issue_row() would not write for
        *role* raises ValueError.
    """
    found = _ROW.fullmatch(line)
    unseen = product(
        (False, True), ("", *TOPOLOGIES), (False, True), (*WHOLE, *ALL_PARTS)
    )
    for vpn, db_topology, migration, part in unseen if found else ():
        failure = Failure(
            found["mode"],
            found["variant"] or "",
            found["network"] or CLEARNET,
            found["distro"] or "",
            found["filesystem"] or "",
            found["architecture"] or "",
            vpn,
            db_topology,
            migration,
            part,
        )
        if issue_row(role, failure) == line:
            return failure
    raise ValueError(f"no row of {role}")


def issue_body(
    role: str,
    failures: list[Failure],
    *,
    run_url: str,
    excerpt: str,
) -> str:
    rows = "\n".join(issue_row(role, failure) for failure in failures)
    return (
        f"Role **{role}** failed on `main`.\n\n"
        f"Run: {run_url}\n\n"
        f"Failed deploys:\n{rows}\n\n"
        f"Download the artifacts from the run page above.\n\n"
        f"{excerpt}\n"
    )


def read_report(text: str) -> Report | None:
    """
    Args:
        text: body or comment of an issue.

    Returns:
        What issue_body() was given to write *text*, None when *text* holds
        no report. A report that does not read back, or that somebody put a
        note above, raises ValueError.
    """
    if _HEAD not in text:
        return None
    found = _REPORT.match(text)
    if found is None:
        raise ValueError("no report of this program")
    role = found["role"]
    rows = [read_row(role, line) for line in found["rows"].split("\n")]
    return Report(role, found["run_url"], rows)


def _combination(row: Failure) -> Failure:
    return row._replace(distro="", filesystem="")


def _same_failures(
    row: Failure, failures: set[tuple[int, Failure]]
) -> list[tuple[int, Failure]]:
    return [
        (run, other)
        for run, other in failures
        if _combination(other) == _combination(row)
    ]


def tied_axes(row: Failure, failures: set[tuple[int, Failure]]) -> list[str]:
    """
    Args:
        row: the row to prove.
        failures: run id and combination of every known failure of its role.

    Returns:
        The axes among distro and filesystem a proof has to share with *row*:
        those on which the same combination failed at least twice and never
        with another value.
    """
    same = [other for _, other in _same_failures(row, failures)]
    return [
        axis
        for axis in ("distro", "filesystem")
        if len(same) > 1 and len({getattr(other, axis) for other in same}) == 1
    ]


def proof(
    row: Failure, failures: set[tuple[int, Failure]], seen: list[Deploy]
) -> Deploy | None:
    """
    Args:
        row: the row to prove.
        failures: run id and combination of every known failure of its role,
            *row* included.
        seen: deploy jobs of its role, newest run first.

    Returns:
        The newest job that passed the same combination after it failed for
        the last time, None when there is none.
    """
    last_red = max(run for run, _ in _same_failures(row, failures))
    tied = tied_axes(row, failures)
    for deploy in seen:
        if (
            deploy.run > last_red
            and deploy.conclusion == "success"
            and _combination(deploy.row) == _combination(row)
            and all(getattr(deploy.row, axis) == getattr(row, axis) for axis in tied)
        ):
            return deploy
    return None


def judge(
    role: str, rows: list[tuple[int, Failure]], variants: int, seen: list[Deploy]
) -> tuple[list[tuple[Failure, Deploy]], list[str]]:
    """
    Args:
        role: role of the report.
        rows: run id and combination of every row it records.
        variants: how many variants the role declares.
        seen: deploy jobs of the role, newest run first.

    Returns:
        Every proven row with the job that proves it, and one line per row
        that is still open.
    """
    failures = {*rows, *((it.run, it.row) for it in seen if it.conclusion in RED)}
    proofs = []
    missing = []
    for run, row in rows:
        green = proof(row, failures, seen)
        if any(int(index) >= variants for index in row.variant.split("-") if index):
            missing.append(f"{issue_row(role, row)}, run {run}: variant is gone")
        elif green is None:
            missing.append(f"{issue_row(role, row)}, run {run}: no proof")
        else:
            proofs.append((row, green))
    return proofs, missing


def settled_body(role: str, proofs: list[tuple[Failure, Deploy]]) -> str:
    """
    Args:
        role: role of the report.
        proofs: every row with the job that proves it.

    Returns:
        The comment the issue closes with.
    """
    rows = "\n".join(
        f"{issue_row(role, row)}, passed on "
        f"`{green.row.distro}`/`{green.row.filesystem}` in {green.url}"
        for row, green in proofs
    )
    return (
        "Every failed deploy of this report has a later pass on `main`. The pass "
        "may be on another distro or filesystem; each line names where it failed "
        f"and where it passed.\n\n{rows}\n"
    )
