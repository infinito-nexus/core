from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from cli.meta.roles.lifecycle.evidence.live import LiveConfig, LiveSources
from cli.meta.roles.lifecycle.evidence.report import render
from utils.cache.files import read_text
from utils.roles.lifecycle_evidence.criteria.inventory import load_groups
from utils.roles.lifecycle_evidence.proposal import Context, evaluate
from utils.roles.lifecycle_evidence.recorded import RecordedSources
from utils.roles.lifecycle_evidence.wave.plan import by_role, plan_to_dict
from utils.roles.meta_lookup import get_role_lifecycle

LIVE_KEYS = ("repo", "scan_runs", "history_depth", "probe_timeout")


def _add_scope_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("roles", nargs="*", help="Role ids to evaluate; none: every role.")
    p.add_argument("--roles-dir", type=Path, required=True, help="The roles tree.")
    p.add_argument(
        "--runs",
        type=int,
        required=True,
        help="N: consecutive runs on upstream main that deployed a role and "
        "must all be green.",
    )
    p.add_argument(
        "--inventory",
        type=Path,
        required=True,
        help="The production inventory (file, or directory of inventory files).",
    )
    p.add_argument(
        "--production-domain",
        required=True,
        help="DOMAIN_PRIMARY of the production instance the probe asks.",
    )
    p.add_argument(
        "--agent-accounts",
        nargs="*",
        required=True,
        help="GitHub logins of agent accounts whose approval is no external review.",
    )
    p.add_argument(
        "--previous-plan",
        type=Path,
        required=True,
        help="The previous wave's plan JSON; a demotion needs the same "
        "criterion failed there too. The first wave passes a plan whose "
        "'verdicts' list is empty.",
    )
    p.add_argument("--plan-out", type=Path, help="Write the plan JSON here.")


def _add_source_arguments(p: argparse.ArgumentParser) -> None:
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--recorded", type=Path, help="Recorded evidence JSON instead of live data."
    )
    source.add_argument(
        "--live", action="store_true", help="Fetch evidence via gh, git and HTTP."
    )
    p.add_argument("--repo", help="--live: owner/repo of the upstream repository.")
    p.add_argument("--scan-runs", type=int, help="--live: completed main runs to read.")
    p.add_argument(
        "--history-depth",
        type=int,
        help="--live: commits per role followed to their pull requests.",
    )
    p.add_argument(
        "--probe-timeout", type=float, help="--live: seconds per production probe."
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="infinito meta roles lifecycle evidence",
        description="Print each role's current and next lifecycle stage, the "
        "evidence for every criterion of the next stage, and the promotion or "
        "demotion the evidence supports.",
    )
    _add_scope_arguments(p)
    _add_source_arguments(p)
    return p


def _sources(args: argparse.Namespace, parser: argparse.ArgumentParser):
    if args.recorded is not None:
        if not args.recorded.is_file():
            parser.error(f"argument --recorded: no such file: {args.recorded}")
        return RecordedSources(json.loads(read_text(str(args.recorded))))
    for key in LIVE_KEYS:
        if getattr(args, key) is None:
            parser.error(f"argument --{key.replace('_', '-')} is required with --live")
    return LiveSources(
        LiveConfig(
            repo=args.repo,
            scan_runs=args.scan_runs,
            history_depth=args.history_depth,
            probe_timeout=args.probe_timeout,
            git_root=args.roles_dir.resolve().parent,
            domain=args.production_domain,
        )
    )


def _checked_roles(args: argparse.Namespace, parser: argparse.ArgumentParser):
    if args.runs < 1:
        parser.error("argument --runs: N must be at least 1")
    if not args.inventory.exists():
        parser.error(
            f"argument --inventory: no such file or directory: {args.inventory}"
        )
    if not args.roles_dir.is_dir():
        parser.error(f"argument --roles-dir: no such directory: {args.roles_dir}")
    roles_dir = args.roles_dir.resolve()
    unknown = [r for r in args.roles if not (roles_dir / r).is_dir()]
    if unknown:
        parser.error(f"argument roles: not in {roles_dir}: {', '.join(unknown)}")
    if args.roles:
        return roles_dir, args.roles
    return roles_dir, sorted(p.name for p in roles_dir.iterdir() if p.is_dir())


def _previous(args: argparse.Namespace, parser: argparse.ArgumentParser):
    path = args.previous_plan
    if not path.is_file():
        parser.error(f"argument --previous-plan: no such file: {path}")
    plan = json.loads(read_text(str(path)))
    if not isinstance(plan, dict) or not isinstance(plan.get("verdicts"), list):
        parser.error(f"argument --previous-plan: no 'verdicts' list in {path}")
    return by_role(plan)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    roles_dir, roles = _checked_roles(args, parser)
    previous = _previous(args, parser)
    sources = _sources(args, parser)
    ctx = Context(
        roles_dir=roles_dir,
        sources=sources,
        runs=sources.ci_runs(),
        n=args.runs,
        groups=load_groups(args.inventory),
        inventory=str(args.inventory),
        domain=args.production_domain,
        agents=frozenset(args.agent_accounts),
        previous=previous,
    )
    verdicts = []
    for role in roles:
        current = get_role_lifecycle(roles_dir / role, role_name=role) or ""
        verdict = evaluate(role, current, ctx)
        verdicts.append(verdict)
        sys.stdout.write(render(verdict) + "\n")
    if args.plan_out is not None:
        args.plan_out.write_text(
            json.dumps(plan_to_dict(verdicts, args.runs), indent=2) + "\n",
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
