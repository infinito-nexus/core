from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from utils.cache.files import read_text
from utils.roles.lifecycle_evidence.wave.apply import (
    apply_wave,
    commit_message,
    services_file,
)
from utils.roles.lifecycle_evidence.wave.body import render_body
from utils.roles.lifecycle_evidence.wave.plan import changes


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="infinito meta roles lifecycle wave",
        description="Apply the lifecycle changes of an evidence plan, take back "
        "every change the lifecycle rules reject, and write the per-role commit "
        "list and the pull request body.",
    )
    p.add_argument("--plan", type=Path, required=True, help="The evidence plan JSON.")
    p.add_argument("--roles-dir", type=Path, required=True, help="The roles tree.")
    p.add_argument(
        "--repo", required=True, help="owner/repo the body links paths into."
    )
    p.add_argument(
        "--guard-tests",
        nargs="+",
        required=True,
        help="unittest modules holding the lifecycle-reference and "
        "eol-dependency rules; a failing run takes the change back.",
    )
    p.add_argument(
        "--commits-out",
        type=Path,
        required=True,
        help="Write one 'role<TAB>path<TAB>message' line per applied change.",
    )
    p.add_argument(
        "--body-out", type=Path, required=True, help="Write the PR body here."
    )
    return p


def guard_runner(tests: list[str], cwd: Path):
    """Args:
        tests: the unittest modules of the guard rules.
        cwd: the directory they run in.

    Returns:
        A callable running them once per call with this interpreter: ``""``
        on success, the combined output otherwise, ``failed`` when there is
        none.
    """
    argv = [sys.executable, "-m", "unittest", *tests]

    def run() -> str:
        done = subprocess.run(
            argv, cwd=cwd, check=False, capture_output=True, text=True
        )
        if done.returncode == 0:
            return ""
        if done.stdout or done.stderr:
            return done.stdout + done.stderr
        return "failed"

    return run


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.plan.is_file():
        parser.error(f"argument --plan: no such file: {args.plan}")
    if not args.roles_dir.is_dir():
        parser.error(f"argument --roles-dir: no such directory: {args.roles_dir}")
    roles_dir = args.roles_dir.resolve()
    plan = json.loads(read_text(str(args.plan)))
    applied, held = apply_wave(
        roles_dir, changes(plan), guard_runner(args.guard_tests, roles_dir.parent)
    )
    args.commits_out.write_text(
        "".join(
            f"{v.role}\t"
            f"{services_file(roles_dir, v.role).relative_to(roles_dir.parent)}\t"
            f"{commit_message(v)}\n"
            for v in applied
        ),
        encoding="utf-8",
    )
    args.body_out.write_text(
        render_body(applied, held, plan["runs"], args.repo), encoding="utf-8"
    )
    print(f"applied {len(applied)} change(s), held back {len(held)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
