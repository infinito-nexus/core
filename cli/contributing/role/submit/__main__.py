from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from cli.administration.roles.manifest import entry_errors
from cli.contributing.role.audit.findings import CoreTree
from cli.contributing.role.official.registry import write_entry
from cli.contributing.role.repository.render import ROLES_DIR
from cli.contributing.role.submit.check import (
    Submission,
    changed,
    submission_errors,
)
from cli.contributing.role.submit.entry import Verified, build_entry, read_release
from cli.contributing.role.verify.hashes import sha256
from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.custom import MANIFEST_FILE


def _fail(errors: list[str]) -> int:
    for error in errors:
        print(error, file=sys.stderr)
    return 1


def _artefact(path: Path) -> bytes:
    return Path.read_bytes(  # nocheck: cache-read
        path
    )


def _registry(path: Path) -> dict:
    data = load_yaml_any(str(path), default_if_missing={})
    return data if isinstance(data, dict) else {}


def _entry(args: argparse.Namespace) -> int:
    release, errors = read_release(args.repository, args.url, args.tag)
    if release is None:
        return _fail(errors)
    job_list = _artefact(args.job_list)
    entry = build_entry(
        release,
        args.maintainer,
        Verified(args.run, args.at, sha256(job_list)),
        args.bundled == "true",
    )
    errors = entry_errors(release.role, entry)
    if errors:
        return _fail(errors)
    registry = PROJECT_ROOT / MANIFEST_FILE
    write_entry(registry, release.role, entry)
    print(f"{MANIFEST_FILE}: {release.role} {release.version} ({release.commit})")
    return 0


def _changed(args: argparse.Namespace) -> int:
    rows, errors = changed(
        _registry(args.base), _registry(PROJECT_ROOT / MANIFEST_FILE)
    )
    if errors:
        return _fail(errors)
    print(json.dumps(rows, separators=(",", ":")))
    return 0


def _check(args: argparse.Namespace) -> int:
    entry = _registry(PROJECT_ROOT / MANIFEST_FILE).get(args.role)
    if not isinstance(entry, dict):
        return _fail([f"{args.role}: {MANIFEST_FILE} lists no such role"])
    run_text = args.run_json.read_text(  # nocheck: cache-read
        encoding="utf-8"
    )
    run = json.loads(run_text)
    job_list = _artefact(args.job_list)
    submission = Submission(
        args.role,
        entry,
        args.repository,
        run if isinstance(run, dict) else {},
        job_list,
    )
    errors = submission_errors(
        submission,
        CoreTree(PROJECT_ROOT / ROLES_DIR, PROJECT_ROOT / MANIFEST_FILE, PROJECT_ROOT),
    )
    if errors:
        return _fail(errors)
    print(f"{args.role}: submission checks pass")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cli contributing role submit",
        description=(
            "Submit an i8-role-<name> repository to the official registry: "
            "entry writes its registry entry from a local clone at a release "
            "tag and opens nothing; changed lists the entries a pull request "
            "adds or changes; check runs the submission checks of one entry."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    entry = commands.add_parser("entry", help="write the registry entry of a tag")
    entry.add_argument("--repository", required=True, type=Path, help="local clone")
    entry.add_argument("--url", required=True, help="https URL of the repository")
    entry.add_argument("--tag", required=True, help="the release tag vX.Y.Z")
    entry.add_argument("--maintainer", required=True, help="owner of the repository")
    entry.add_argument(
        "--bundled", required=True, choices=("true", "false"), help="pull everywhere"
    )
    entry.add_argument("--run", required=True, help="https URL of the green verify run")
    entry.add_argument("--at", required=True, help="date of that run, YYYY-MM-DD")
    entry.add_argument(
        "--job-list", required=True, type=Path, help="the run's job-list.json"
    )
    listed = commands.add_parser("changed", help="matrix of added or changed entries")
    listed.add_argument(
        "--base", required=True, type=Path, help="the registry of the base branch"
    )
    check = commands.add_parser("check", help="check one submitted entry")
    check.add_argument("--role", required=True, help="the submitted role")
    check.add_argument(
        "--repository", required=True, type=Path, help="clone at the entry's tag"
    )
    check.add_argument(
        "--run-json",
        required=True,
        type=Path,
        help="the verify run as the API gives it",
    )
    check.add_argument(
        "--job-list", required=True, type=Path, help="the run's job-list.json"
    )
    args = parser.parse_args(argv)
    handlers = {"entry": _entry, "changed": _changed, "check": _check}
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
