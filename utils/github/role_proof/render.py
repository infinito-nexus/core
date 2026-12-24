from __future__ import annotations

from typing import TYPE_CHECKING

from utils.github.role_proof.model import (
    CANONICAL,
    FAILED,
    INITIAL,
    PARTIAL,
    PASSED,
    SKIPPED,
    UNMARKED,
    UNREADABLE,
    UPDATE,
    valid_role,
)
from utils.github.role_proof.verdict import COVERED, NOT_RUN, UNTESTED, outcome

if TYPE_CHECKING:
    from utils.github.role_proof.model import BrowserRun, CliRun, RoleProof
    from utils.github.role_proof.verdict import Installation, Report, RoleVerdict
    from utils.github.variant.label import Label

PAGE_BYTES = 60_000
_NOTE_BYTES = 300
_LISTED_ROWS = 10
_LISTED_ROLES = 50
_SHOWN_RUNS = 20
_SHOWN_SKIPS = 3
_VARIANT_LENGTH = 20

_HELP = "docs/contributing/artefact/git/pull-request.md#role-proof-"
_LEGEND = (
    "Flaky: failed first, passed on a retry, counts as passed. "
    "SKIP: a command line test left something out, so it does not count as passed; "
    "`...` stands for a word that could be a secret or an address."
)
_REASONS = {
    FAILED: "a test of it failed or left no readable report",
    PARTIAL: "a test of it skipped part of its checks, see SKIP",
    SKIPPED: "its tests were only skipped",
    UNREADABLE: "its test ran, but the log does not show the result",
    UNTESTED: "it was installed, but no test of it ran",
}
_CLI_TEXT = {
    PASSED: "passed",
    PARTIAL: "passed in part",
    SKIPPED: "skipped",
    FAILED: "**failed**",
    UNREADABLE: "no result in the log",
}
_DEPLOYS = {INITIAL: "first deploy", UPDATE: "update", UNMARKED: "unknown deploy"}
_CONCLUSIONS = {
    "success": "green job",
    "failure": "failed job",
    "cancelled": "cancelled job",
    "timed_out": "job that ran out of time",
    "startup_failure": "job that did not start",
}


def role_text(role: str) -> str:
    return f"`{role}`" if valid_role(role) else "a role with an invalid name"


def description(report: Report) -> str:
    """
    Returns:
        the verdict in one line without Markdown, short enough for a commit
        status.
    """
    rows, roles = len(report.installations), len(report.roles)
    touched = (
        f"{roles - report.missing} of {roles} touched roles proven"
        if roles
        else "no role touched"
    )
    green = (
        f"{rows - len(report.not_green)} of {rows} installations green"
        if rows
        else "no installation ran"
    )
    text = f"{touched}, {green}"
    return text if report.complete else f"{text}, list of changed files incomplete"


def page(report: Report, run_url: str) -> str:
    """
    Args:
        report: the verdict on one pull request.
        run_url: the address of the run the rows belong to.

    Returns:
        the page as Markdown: verdict, rows that are not green, table. It takes
        at most ``PAGE_BYTES``; in a table that is too long the first line of
        every role goes before the second one of any.
    """
    head, foot = _head(report, run_url), _foot(report, run_url)
    blind = any(row.proof is None for row in report.installations)
    lines = [
        line
        for verdict in report.roles
        for line in enumerate(_lines(verdict, run_url, blind))
    ]
    room = PAGE_BYTES - _NOTE_BYTES - len("\n".join([*head, *foot]).encode())
    kept = set()
    for place in sorted(range(len(lines)), key=lambda place: lines[place][0]):
        size = len(lines[place][1].encode()) + 1
        if size <= room:
            kept.add(place)
            room -= size
    cut = [number for place, (number, _) in enumerate(lines) if place not in kept]
    if cut:
        note = (
            f"Too long: {len(cut)} table lines are left out, "
            f"and with them {cut.count(0)} touched roles."
        )
        foot = ["", note, *foot]
    shown = [lines[place][1] for place in sorted(kept)]
    return "\n".join([*head, *shown, *foot]) + "\n"


def _head(report: Report, run_url: str) -> list[str]:
    verdict = "✅ **Proven**" if report.proven else "❌ **Not proven**"
    run = f"[run {run_url.rsplit('/', 1)[-1]}]({run_url})"
    lines = [
        "## 🧾 Role proof",
        "",
        f"{verdict}: {description(report)}.",
        "",
        f"Tested commit: {report.commit}, {run}. A newer push needs a new run.",
    ]
    if report.not_green:
        rows = [
            f"{_installation(row, run_url)}: {_problem(row)}"
            for row in report.not_green
        ]
        lines += ["", "### ❌ Installations that are not green", ""]
        lines += [f"- {text}" for text in _first(rows, _LISTED_ROWS, "installations")]
    if report.roles:
        lines += [
            "",
            "| Touched role | Proof | Installation | Tests |",
            "|---|---|---|---|",
        ]
    return lines


def _foot(report: Report, run_url: str) -> list[str]:
    lines = []
    if report.removed:
        names = _first(list(map(role_text, report.removed)), _LISTED_ROLES, "roles")
        lines += ["", f"Removed by this pull request, not judged: {', '.join(names)}."]
    if report.roles:
        repository = run_url.partition("/actions/")[0]
        link = f"[What to do about a MISSING role]({repository}/blob/HEAD/{_HELP})"
        lines += ["", f"{_LEGEND} {link}"]
    return lines


def _lines(verdict: RoleVerdict, run_url: str, blind: bool) -> list[str]:
    role, result = role_text(verdict.role), _result(verdict, blind)
    if not verdict.runs:
        return [f"| {role} | {result} | none | none |"]
    if verdict.state == COVERED:
        row, entry = verdict.runs[0]
        more = f" and {len(verdict.runs) - 1} more" if verdict.runs[1:] else ""
        where = f"{_installation(row, run_url)}{more}"
        proof = result if row.green else _doubted(result)
        return [f"| {role} | {proof} | {where} | {_tests(row, entry)} |"]
    lines = []
    for row, entry in verdict.runs:
        if outcome(entry) != verdict.state:
            proof = "⚠️ not proven here"
        elif verdict.missing or row.green:
            proof = result
        else:
            proof = _doubted(result)
        where = _installation(row, run_url)
        lines.append(f"| {role} | {proof} | {where} | {_tests(row, entry)} |")
    return lines


def _doubted(result: str) -> str:
    """A run of tests that was killed leaves only the passed ones behind."""
    return f"{result.replace('✅', '⚠️')}, but this installation is not green"


def _result(verdict: RoleVerdict, blind: bool) -> str:
    """
    Args:
        verdict: the verdict on one touched role.
        blind: whether a row of the run left no valid result file, so nobody
            knows which roles it ran.
    """
    if verdict.state == PASSED:
        return "✅ passed"
    if verdict.state == COVERED:
        return "✅ covered: a helper, installed with another role"
    if verdict.state == NOT_RUN:
        known = " with a result file" if blind else ""
        return f"❌ **MISSING**: no installation{known} ran it"
    return f"❌ **MISSING**: {_REASONS[verdict.state]}"


def _installation(row: Installation, run_url: str) -> str:
    return f"[{_row_text(row)}]({run_url}/job/{row.job_id})"


def _row_text(row: Installation) -> str:
    label = row.label
    if label is None:
        return "job with an unreadable title"
    variant = f"variant {label.variant}" if label.variant else "all variants"
    parts = [
        f"{row.role or 'role new to the default branch'} {variant[:_VARIANT_LENGTH]}",
        label.mode,
        label.network,
        label.distro,
        label.filesystem,
        label.architecture,
        *(["tunnel"] if label.vpn else []),
    ]
    return ", ".join(parts)


def _problem(row: Installation) -> str:
    ended = _CONCLUSIONS.get(row.conclusion, "job without a known result")
    if row.proof is None:
        return f"{ended}, no valid result file"
    return f"{ended}, a test in it failed" if row.failed_test else ended


def _tests(row: Installation, entry: RoleProof) -> str:
    runs = [_browser(run, row.label) for run in entry.browser]
    runs += [_command_line(run) for run in entry.cli]
    return "<br>".join(_first(runs, _SHOWN_RUNS, "test runs")) or "none of its own"


def _browser(run: BrowserRun, label: Label) -> str:
    network = "" if run.network == CANONICAL else f" over {run.network}"
    variant = "unknown variant" if run.variant is None else f"variant {run.variant}"
    other = "" if label.variant == str(run.variant) else f", {variant}"
    where = f"browser{network}{other}, {_DEPLOYS[run.deploy_pass]}"
    counts = run.counts
    if counts is None:
        return f"{where}: **report unreadable**"
    failed = f"{counts.failed} failed"
    numbers = [f"{counts.passed} passed", f"**{failed}**" if counts.failed else failed]
    if counts.flaky is None:
        numbers.append("flaky not recorded")
    elif counts.flaky:
        numbers.append(f"**{counts.flaky} flaky**")
    if counts.skipped:
        numbers.append(f"{counts.skipped} skipped")
    if run.retried:
        numbers.append("a repetition of what failed first")
    return f"{where}: {', '.join(numbers)}"


def _command_line(run: CliRun) -> str:
    number = f", round {run.round}" if run.round > 1 else ""
    text = f"command line{number}, {_DEPLOYS[run.deploy_pass]}: {_CLI_TEXT[run.result]}"
    skips = [f"`{line}`" for line in run.skips]
    return "<br>".join([text, *_first(skips, _SHOWN_SKIPS, "SKIP lines")])


def _first(texts: list[str], most: int, what: str) -> list[str]:
    more = len(texts) - most
    return texts if more <= 0 else [*texts[:most], f"{more} more {what}"]
