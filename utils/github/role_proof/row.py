from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from cli.meta.ci.roles.runtime.csvio import read_csv
from cli.meta.ci.roles.runtime.model import HOST_SKIPPED
from utils.github.role_proof.browser import browser_runs
from utils.github.role_proof.deploy_log import DeployLog, read_log
from utils.github.role_proof.model import RoleProof
from utils.github.role_proof.skip import known_parts, public_line

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path

    from utils.github.role_proof.model import CliRun

_SHARED_TESTS = "test-e2e-cli"


def role_proofs(
    *, runtimes: Path, log: Path, reports: Path, roles_dir: Path
) -> tuple[RoleProof, ...]:
    """
    Args:
        runtimes: the CSV ``cli.meta.ci.roles.runtime`` wrote for the row.
        log: the Ansible log of the row.
        reports: the folder of its browser reports. A deploy that broke early
            left any of these three out, which then name no role.
        roles_dir: the role tree the row deployed.

    Returns:
        one entry per role the row ran, by name.
    """
    found = _log(log)
    browser = browser_runs(reports, found.retried)
    ran = _ran(runtimes) | set(browser) | set(found.cli)
    return tuple(
        RoleProof(
            role=role,
            browser=tuple(browser.get(role, ())),
            cli=tuple(_public(found.cli.get(role, ()), roles_dir / role)),
        )
        for role in sorted(ran)
        if (roles_dir / role).is_dir()
    )


def _public(runs: Sequence[CliRun], role: Path) -> Iterator[CliRun]:
    known = (
        known_parts((role, role.parent / _SHARED_TESTS))
        if any(run.skips for run in runs)
        else frozenset()
    )
    for run in runs:
        yield replace(run, skips=tuple(public_line(line, known) for line in run.skips))


def _log(path: Path) -> DeployLog:
    if not path.is_file():
        return DeployLog(cli={}, retried=set())
    with path.open(encoding="utf-8", errors="replace") as lines:
        return read_log(lines)


def _ran(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    return {
        record.role
        for record in read_csv(path)
        if set(record.host_map.values()) - {HOST_SKIPPED}
    }
