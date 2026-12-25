"""Prove on the pull request which touched role passed which tests."""

from __future__ import annotations

import argparse
import subprocess
import sys
from functools import partial
from pathlib import Path

from cli.contributing.update.merge.github import run_gh
from utils.cache import PROJECT_ROOT
from utils.github.role_proof import pull_request
from utils.github.role_proof.model import (
    SCHEMA,
    Proof,
    ProofError,
    dumped,
    parsed,
    row_of,
    title_label,
)
from utils.github.role_proof.render import description, page
from utils.github.role_proof.row import role_proofs
from utils.github.role_proof.rule import needs_own_test
from utils.github.role_proof.run import Run, held_roles, installations
from utils.roles.display import display_names


def write_row(args: argparse.Namespace) -> None:
    label = title_label(args.title)
    if label is None:
        raise ProofError(f"the title {args.title!r} does not name every axis")
    proof = Proof(
        schema=SCHEMA,
        commit=args.commit,
        label=args.title,
        row=row_of(label, args.role),
        roles=role_proofs(
            runtimes=args.runtimes,
            log=args.log,
            reports=args.reports,
            roles_dir=PROJECT_ROOT / "roles",
        ),
    )
    text = dumped(proof)
    parsed(text)
    args.output.write_text(text, encoding="utf-8")


def write_report(args: argparse.Namespace) -> None:
    """A break in here leaves the status pending, so no older success stands."""
    run = Run(run_gh, args.repo, args.base, args.run_id, args.sha)
    try:
        numbers = pull_request.numbers(run)
    except subprocess.SubprocessError:
        text = f"run {run.number} could not look for a pull request"
        pull_request.status(run, pull_request.PENDING, text)
        raise
    if not numbers:
        _append(
            args.summary,
            f"No open pull request would merge {run.commit} into {run.base}, "
            "so there is no role proof.\n",
        )
        return
    pull_request.status(run, pull_request.PENDING, f"run {run.number} is being judged")
    held = held_roles(run)
    rows = installations(run, held, display_names().decode)
    needed = partial(needs_own_test, root=PROJECT_ROOT)
    reports = {
        number: pull_request.judged(run, number, rows, held, needed)
        for number in numbers
    }
    for number, report in reports.items():
        text = page(report, run.url)
        _append(args.summary, text)
        pull_request.comment(run, number, text)
    weakest = min(reports.values(), key=lambda report: report.proven)
    state = pull_request.SUCCESS if weakest.proven else pull_request.FAILURE
    pull_request.status(run, state, description(weakest))


def _append(summary: Path, text: str) -> None:
    with summary.open("a", encoding="utf-8") as handle:
        handle.write(text)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)

    row = commands.add_parser("row", help="write the result file of one deploy row")
    for name in ("commit", "title", "role"):
        row.add_argument(f"--{name}", required=True)
    for name in ("runtimes", "log", "reports", "output"):
        row.add_argument(f"--{name}", required=True, type=Path)
    row.set_defaults(run=write_row)

    report = commands.add_parser("report", help="publish the proof of a finished run")
    for name in ("repo", "base", "sha"):
        report.add_argument(f"--{name}", required=True)
    report.add_argument("--run-id", required=True, type=int)
    report.add_argument("--summary", required=True, type=Path)
    report.set_defaults(run=write_report)

    args = parser.parse_args(argv)
    args.run(args)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
