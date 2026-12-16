from __future__ import annotations

import argparse
import sys
from pathlib import Path

from cli.contributing.role.repository.render import CALLER, ROLES_DIR
from cli.contributing.role.verify.hashes import (
    caller_drift,
    pinned_template,
    read_pin,
    sha256,
)
from cli.contributing.role.verify.jobs import canonical, job_list, job_list_drift
from utils.cache import PROJECT_ROOT


def _fail(errors: list[str]) -> int:
    for error in errors:
        print(error, file=sys.stderr)
    return 1


def _jobs(role: str, output: Path) -> int:
    if not (PROJECT_ROOT / ROLES_DIR / role).is_dir():
        return _fail([f"role: {ROLES_DIR}/{role} is not placed in this core checkout"])
    jobs = job_list(role)
    if not jobs:
        return _fail(
            [
                (
                    f"jobs: core's axis logic gives {role} no deploy job; check "
                    "its lifecycle and the deploy modes its meta offers"
                )
            ]
        )
    text = canonical(jobs)
    output.write_text(text, encoding="utf-8")
    print(f"jobs_sha256 {sha256(text.encode('utf-8'))} ({len(jobs)} jobs)")
    return 0


def _check(repository: Path, role: str, jobs: Path) -> int:
    core, errors = read_pin(repository)
    if not (repository / ROLES_DIR / role).is_dir():
        errors.append(f"role: {ROLES_DIR}/{role} is missing in {repository}")
    if core is not None:
        template, missing = pinned_template(PROJECT_ROOT, core)
        errors.extend(missing)
        if template is not None:
            errors.extend(caller_drift(repository, role, core, template))
    errors.extend(job_list_drift(jobs, role))
    if errors:
        return _fail(errors)
    caller = (repository / CALLER).read_bytes()  # nocheck: cache-read
    listed = jobs.read_bytes()  # nocheck: cache-read
    print(f"caller_sha256 {sha256(caller)}")
    print(f"commit {core.commit}")
    print(f"jobs_sha256 {sha256(listed)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cli contributing role verify",
        description=(
            "Prove an i8-role-<name> repository identical to the core checkout "
            "it runs in: jobs writes the job list core's axis logic gives the "
            "placed role, check compares the three hashes of the caller file, "
            "its uses commit and that job list, and fails on any drift."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    jobs_parser = commands.add_parser(
        "jobs", help="write the role's job list as job-list.json"
    )
    jobs_parser.add_argument("--role", required=True, help="the placed role")
    jobs_parser.add_argument(
        "--output", required=True, type=Path, help="file the job list is written to"
    )
    check_parser = commands.add_parser(
        "check", help="compare caller, uses commit and job list hashes"
    )
    check_parser.add_argument(
        "--repository", required=True, type=Path, help="the role repository root"
    )
    check_parser.add_argument("--role", required=True, help="the role it holds")
    check_parser.add_argument(
        "--job-list",
        required=True,
        type=Path,
        help="the job-list.json artefact of the verify run",
    )
    args = parser.parse_args(argv)
    if args.command == "jobs":
        return _jobs(args.role, args.output)
    return _check(args.repository, args.role, args.job_list)


if __name__ == "__main__":
    sys.exit(main())
