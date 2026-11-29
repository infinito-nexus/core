#!/usr/bin/env python3
from __future__ import annotations

import argparse
import subprocess
import sys
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from cli.contributing.update.apps.api import Setup, gh_failure, run_gh, run_http
from cli.contributing.update.apps.checks import (
    coverage_problem,
    environment_problem,
    installations_problem,
    key_age_problem,
    main_bypass_problem,
    missing_secrets,
    stale_problem,
    stray_problem,
    update_ruleset_problem,
    updater_secrets_problem,
)
from cli.contributing.update.apps.fixes import (
    delete_stale_branches,
    drop_stray_copies,
    ensure_environment,
    explain_coverage,
    fix_installations,
    guide_main_bypass,
    guide_update_ruleset,
    onboard_app,
    prove_held_key,
    rotate_updater_key,
    settle_updater_key,
)
from cli.contributing.update.apps.spec import (
    APPS,
    EXIT_NOT_YET,
    MAIN_BRANCH,
    MAIN_RULESET,
    MERGE_ENVIRONMENT,
    UPDATER_ENVIRONMENT,
    AppRequestError,
    NotYetError,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from cli.contributing.update.apps.api import Ask, Gh, Http, Say


class Step(NamedTuple):
    name: str
    check: Callable[[Setup], str | None]
    fix: Callable[[Setup], None]


def environment_step(env: str) -> Step:
    return Step(
        f"environment {env}, deployable from {MAIN_BRANCH} only",
        partial(environment_problem, env=env),
        partial(ensure_environment, env=env),
    )


STEPS = (
    environment_step(UPDATER_ENVIRONMENT),
    Step(
        "translation App key as repository secrets",
        partial(missing_secrets, role="translate"),
        partial(onboard_app, role="translate"),
    ),
    Step(
        f"updater App key in environment {UPDATER_ENVIRONMENT}",
        updater_secrets_problem,
        rotate_updater_key,
    ),
    environment_step(MERGE_ENVIRONMENT),
    Step(
        f"merge App key in environment {MERGE_ENVIRONMENT}",
        partial(missing_secrets, role="merge"),
        partial(onboard_app, role="merge"),
    ),
    Step(
        "prerequisite 2: App keys nowhere but in their main-only environment"
        " (its workflow review is confirmed by hand before the bypass)",
        stray_problem,
        drop_stray_copies,
    ),
    Step(
        "updater, translation and merge Apps installed on selected repositories",
        installations_problem,
        fix_installations,
    ),
    Step(
        "prerequisite 1: ruleset guarding update/** and dependabot/**",
        update_ruleset_problem,
        guide_update_ruleset,
    ),
    Step(
        "prerequisite 3: updater key rotated after the translation App, old keys deleted an hour ago",
        key_age_problem,
        settle_updater_key,
    ),
    Step(
        "prerequisite 4: no update/** or dependabot/** head from before that hour",
        stale_problem,
        delete_stale_branches,
    ),
    Step(
        f"merge App the only bypass actor of {MAIN_RULESET} besides the admins",
        main_bypass_problem,
        guide_main_bypass,
    ),
)


def checklist(setup: Setup, steps: Sequence[Step]) -> list[str | None]:
    setup.say(f"\nSetup of {setup.repo}:")
    problems = [step.check(setup) for step in steps]
    for step, problem in zip(steps, problems, strict=True):
        mark = f"✅ {step.name}" if problem is None else f"❌ {step.name}: {problem}"
        setup.say(f"  {mark}")
    return problems


def walk(setup: Setup, steps: Sequence[Step], problems: Sequence[str | None]) -> int:
    """
    Args:
        setup: the run's state.
        steps: the items in the order they depend on each other.
        problems: each item's first check result, ``None`` where it holds.

    Returns:
        0 once every walked item holds, 1 at the first one that still fails.
    """
    fixed = False
    for number, (step, problem) in enumerate(zip(steps, problems, strict=True), 1):
        if (problem is None and not fixed) or step.check(setup) is None:
            continue
        setup.say(f"\nStep {number} of {len(steps)}: {step.name}")
        step.fix(setup)
        fixed = True
        left = step.check(setup)
        if left is not None:
            setup.say(f"   ❌ still not done: {left}")
            setup.say("   Fix it as described above, then run this command again.")
            return 1
        setup.say(f"   ✅ {step.name}")
    return 0


def offer_pem_deletion(setup: Setup) -> None:
    for pem in dict.fromkeys(setup.pems):
        if setup.ask(f"   Delete {pem}? [y/N] ").strip().lower() == "y":
            pem.unlink(missing_ok=True)
            setup.say(f"   deleted {pem}")


def parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Check which parts of the updater, translation and merge App setup "
            "are missing and walk through only those, through gh and the browser."
        )
    )
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--updater-slug", required=True, help="Slug of the updater App")
    parser.add_argument(
        "--translate-slug", required=True, help="Slug of the translation App"
    )
    parser.add_argument("--merge-slug", required=True, help="Slug of the merge App")
    parser.add_argument(
        "--rotate-updater",
        action="store_true",
        help="Generate a new updater key even though one is stored",
    )
    parser.add_argument(
        "--prove",
        action="append",
        choices=sorted(APPS),
        default=[],
        help=(
            "Prove with a key of that App you already hold that its installation "
            "covers the repository; writes no secret. Repeatable"
        ),
    )
    parser.add_argument(
        "--downloads",
        type=Path,
        help="Directory the browser saves into; the newest .pem there is offered",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None, gh: Gh, http: Http, ask: Ask, say: Say) -> int:
    """
    Args:
        argv: command-line arguments; ``None`` reads ``sys.argv``.
        gh: runs ``gh`` with the given arguments and stdin, returns its stdout.
        http: sends one request authenticated as an App, returns status and body.
        ask: reads one answer from the operator.
        say: prints one line to the operator.

    Returns:
        0 once every item holds, ``EXIT_NOT_YET`` while the hour after the
        updater key rotation runs, 1 when a guided step still fails.
    """
    args = parse(argv)
    slugs = {
        "updater": args.updater_slug,
        "translate": args.translate_slug,
        "merge": args.merge_slug,
    }
    setup = Setup(
        gh=gh,
        http=http,
        repo=args.repo,
        slugs=slugs,
        downloads=args.downloads,
        ask=ask,
        say=say,
        rotate=args.rotate_updater,
    )
    try:
        for role in dict.fromkeys(args.prove):
            prove_held_key(setup, role)
        return run(setup)
    except subprocess.CalledProcessError as exc:
        for line in gh_failure(exc):
            say(line)
        return 1
    except AppRequestError as exc:
        say(f"\n❌ {exc}")
        return 1
    finally:
        offer_pem_deletion(setup)


def run(setup: Setup) -> int:
    setup.gh(["auth", "status"], None)
    problems = checklist(setup, STEPS)
    if all(problem is None for problem in problems):
        warn_unproven(setup)
        setup.say("\nEverything is set up; nothing to do.")
        return 0
    try:
        code = walk(setup, STEPS, problems)
    except NotYetError as ready:
        setup.say(
            f"\n⏳ Tokens minted with the old updater keys stay valid until {ready}."
        )
        setup.say(f"   Run this command again after {ready}; it continues from there.")
        code = EXIT_NOT_YET
    final = checklist(setup, STEPS)
    warn_unproven(setup)
    return code or int(any(problem is not None for problem in final))


def warn_unproven(setup: Setup) -> None:
    warning = coverage_problem(setup)
    if warning is not None:
        setup.say(f"  ⚠️ {warning}")
        explain_coverage(setup)


if __name__ == "__main__":
    sys.exit(main(None, run_gh, run_http, input, print))
