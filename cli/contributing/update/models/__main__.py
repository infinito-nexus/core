from __future__ import annotations

import argparse
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from utils.cache import hosts
from utils.models.checks import MAX_AGE_DAYS
from utils.update import fetch
from utils.update.models import answers, plan, rewrite
from utils.update.models.bump import MAJOR

from . import CACHE_DIR

if TYPE_CHECKING:
    from collections.abc import Callable

    from utils.update.models.bump import Bump


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Move the AI model pins of roles/*/meta/models.yml and the "
            "cache.artefacts bound to them to the newest version of the same "
            "family upstream."
        )
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=CACHE_DIR,
        help="Directory keeping the upstream answers and the planned bumps",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned updates without modifying files or the cache",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--breaking",
        action="store_true",
        help="Apply the major bumps the last run planned, for their own PR",
    )
    mode.add_argument(
        "--floor",
        action="store_true",
        help="Rewrite the svc-ai-models store floor and print the file it moved",
    )
    mode.add_argument(
        "--gate",
        action="store_true",
        help=(
            "Fail on a pin upstream has had a newer same-family version for "
            f"over {MAX_AGE_DAYS} days"
        ),
    )
    return parser


def _planned(
    args: argparse.Namespace, get: Callable[..., bytes], today: date
) -> list[Bump]:
    answered, failures = plan.plan(today, get)
    for line in failures + [r for a in answered.values() for r in a.reports]:
        print(f"warning: {line}")
    bumps = [bump for answer in answered.values() for bump in answer.bumps]
    if not args.dry_run:
        cached = answers.read(args.cache_dir / answers.ANSWERS_FILE) or {}
        remembered = answers.remember(cached, answered, today)
        answers.write(args.cache_dir / answers.ANSWERS_FILE, remembered)
        answers.save_plan(args.cache_dir / answers.PLAN_FILE, bumps)
    return [bump for bump in bumps if bump.level != MAJOR]


def _gate(cache_dir: Path, today: date) -> int:
    cached = answers.read(cache_dir / answers.ANSWERS_FILE) or {}
    found = answers.overdue(cached, plan.current_pins(), today)
    for line in found:
        print(f"error: {line}")
    return 1 if found else 0


def main(
    argv: list[str] | None = None,
    get: Callable[..., bytes] = fetch.get,
    today: date | None = None,
) -> int:
    """
    Args:
        argv: the command line, ``sys.argv[1:]`` when None.
        get: reads an https URL, with optional request headers.
        today: the day the updater runs; the system date when None.

    Returns:
        The exit code; 1 when the gate finds a pin behind upstream for too long.
    """
    args = _parser().parse_args(argv)
    day = today or datetime.now(tz=UTC).date()
    if args.floor:
        moved = rewrite.floor_update()
        if moved:
            print(moved.relative_to(hosts.ROLES_DIR.parent))
        return 0
    if args.gate:
        return _gate(args.cache_dir, day)
    if args.breaking:
        plan_file = args.cache_dir / answers.PLAN_FILE
        bumps = [b for b in answers.load_plan(plan_file) if b.level == MAJOR]
    else:
        bumps = _planned(args, get, day)
    if not bumps:
        print("AI model pins are already up to date.")
        return 0
    print("Planned AI model pin updates:")
    for bump in bumps:
        print(f"- {bump.role}/{bump.key}: {bump.note} ({bump.level})")
    if args.dry_run:
        return 0
    for path in rewrite.apply(bumps):
        print(f"- updated {path.relative_to(hosts.ROLES_DIR.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
