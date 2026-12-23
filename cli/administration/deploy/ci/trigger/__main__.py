from __future__ import annotations

import contextlib
import os
import sys
from typing import TYPE_CHECKING

from cli.administration.deploy.ci import gh, runs, selections
from cli.administration.deploy.ci.trigger import ledger, repair
from cli.administration.deploy.ci.trigger import options as cli_args
from cli.administration.deploy.ci.trigger import sources as source_runs
from cli.meta.ci import matrix, query, stages, validate
from utils.github.variant import axes, migration, network, pools, selection, vpn
from utils.roles import lifecycle

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterator

    from cli.administration.deploy.ci.trigger.sources import Selection, Source

_WORKFLOW = "entry-manual-steer.yml"
_SEED = "INFINITO_DISCOVERY_SEED"
_ALL = source_runs.ALL
REFUSED = 1
NOTHING_FAILED = 3
PLAN_ABORTED = 4
NO_RUN = 5
SOURCE_FAILED = 6


def _note(text: str) -> None:
    """Args:
    text: a diagnostic, which never shares stdout with the printed line.
    """
    print(text, file=sys.stderr)


@contextlib.contextmanager
def _seeded(seed: str) -> Iterator[None]:
    """Args:
    seed: the source run's id, ``""`` to leave the discovery order alone.
    """
    previous = os.environ.get(_SEED)
    if seed:
        os.environ[_SEED] = seed
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(_SEED, None)
        else:
            os.environ[_SEED] = previous


def _lifecycles(config: dict[str, str]) -> str:
    """Args:
    config: the dispatch inputs.

    Returns:
        the lifecycle envelope of the dispatched run, which on GitHub does not
        see this machine's ``INFINITO_LIFECYCLES``.
    """
    dispatched = lifecycle.load().context_of(
        on_github=True, repository=None, ref=None, event="workflow_dispatch"
    )
    return config.get("lifecycles") or lifecycle.default_envelope(dispatched)


def _axes(config: dict[str, str]) -> dict:
    """Args:
    config: the dispatch inputs the axes are resolved from.

    Returns:
        the axis keywords :func:`matrix.entries_of` and
        :func:`validate.problems` share.
    """
    return {
        "modes": query.resolve_modes(config.get("mode") or query.ALL_MODES),
        "lifecycles": _lifecycles(config),
        "network_input": network.resolve_network_input(config.get("network")),
        "vpn_mode": vpn.resolve_vpn_mode(config.get("vpn")),
        "distros": pools.resolve_distros(config.get("distros")),
        "filesystems": pools.resolve_filesystems(config.get("filesystem")),
        "migration_mode": migration.resolve_migration_mode(config.get("migration")),
    }


def _entries(
    whitelist: str, priority: str, sweep: int, config: dict[str, str]
) -> list[dict[str, str]]:
    """Args:
    whitelist: the whitelist input, ``__ALL__`` for every role.
    priority: the priority line, empty for the regular line alone.
    sweep: the sweep the discovery rotates by.
    config: the dispatch inputs.

    Returns:
        the matrix entries :func:`matrix.entries_of` discovers.
    """
    return matrix.entries_of(
        whitelist="" if whitelist == _ALL else whitelist,
        priority=priority,
        sweep=sweep,
        architectures=pools.resolve_architectures(config.get("architectures")),
        **_axes(config),
    )


def _planned_priority(
    whitelist: str, priority: str, config: dict[str, str]
) -> tuple[int, int]:
    """Args:
    whitelist: the whitelist input, ``__ALL__`` for every role.
    priority: the priority line as dispatched.
    config: the dispatch inputs, ``offset`` included.

    Returns:
        the priority rows the planner puts into a chunk, and the priority rows
        it discovers in total.
    """
    entries = _entries(whitelist, priority, axes.resolve_sweep(), config)
    plan = matrix.chunks_of(entries, config.get("offset", ""))
    planned = sum(row["priority"] == "true" for chunk in plan for row in chunk)
    return planned, sum(row["priority"] == "true" for row in entries)


def _problems(
    whitelist: str, priority: str, config: dict[str, str]
) -> tuple[list[str], list[str]]:
    """Args:
    whitelist: the whitelist input, empty for the diff or the all-sentinel.
    priority: the priority line as dispatched.
    config: the dispatch inputs the axes are resolved from.

    Returns:
        the errors and the warnings of both inputs.
    """
    resolved = _axes(config)
    dropped = stages.dropped(f"{priority} {whitelist}", resolved["lifecycles"])
    errors: list[str] = []
    warnings: list[str] = []
    for label, tokens in (("whitelist", whitelist), ("priority", priority)):
        found, warned = validate.problems(
            stages.without(tokens, dropped),
            **resolved,
            label=label,
            priority=label == "priority",
        )
        errors += found
        warnings += warned
    if dropped:
        errors.append(stages.refusal(dropped, resolved["lifecycles"]))
    return errors, warnings


def _deployable(
    whitelist: str, priority: str, config: dict[str, str]
) -> tuple[str, str]:
    """Args:
    whitelist: the whitelist input a source run carried over.
    priority: the priority line built from the source runs.
    config: the dispatch inputs, ``lifecycles`` included.

    Returns:
        both lines without the roles the dispatched run drops for their stage,
        which stderr names; that run would refuse them. A whitelist that loses
        its last role becomes the priority line, because the workflow reads an
        empty one as every role the branch changes.
    """
    lifecycles = _lifecycles(config)
    dropped = stages.dropped(f"{priority} {whitelist}", lifecycles)
    if not dropped:
        return whitelist, priority
    _note(f"{stages.report(dropped, lifecycles)}; taken off the retrigger")
    leading = stages.without(priority, dropped)
    kept = stages.without(whitelist, dropped)
    return kept or (leading if whitelist else ""), leading


def _repaired(priority: str, config: dict[str, str]) -> str:
    """Args:
    priority: the priority line, which failed validation.
    config: the dispatch inputs the axes are resolved from.

    Returns:
        the line with every token :func:`repair.line` can repair remapped or
        dropped, each change reported on stderr.
    """
    resolved = _axes(config)
    fixed, reports = repair.line(
        priority,
        lambda token: (
            not validate.problems(
                token,
                **resolved,
                label="priority",
                priority=True,
                discovered_for=priority,
            )[0]
        ),
    )
    for report in reports:
        _note(report)
    return fixed


def _refused(errors: list[str], warnings: list[str]) -> bool:
    """Args:
    errors: the validation errors, each refusing the dispatch.
    warnings: the validation warnings, printed only.

    Returns:
        whether the dispatch is refused.
    """
    for warning in warnings:
        _note(f"warning: {warning}")
    for error in errors:
        _note(f"error: {error}")
    if errors:
        _note(
            f"\n{len(errors)} unusable selection(s); not dispatching. The run "
            "would cancel the one currently in flight on this branch and then "
            "fail its own validation job."
        )
    return bool(errors)


def _resume(
    whitelist: str,
    priority: str,
    config: dict[str, str],
    sources: list[Source],
    carried_offset: str,
) -> None:
    """Args:
    whitelist: the whitelist input, ``__ALL__`` for every role.
    priority: the priority line as dispatched.
    config: the dispatch inputs; ``offset`` is set or dropped in place.
    sources: the source runs.
    carried_offset: the first run's own offset input.
    """
    anchor, proven = source_runs.proven(sources)
    config["offset"] = selections.resume_offset(
        _entries(whitelist, "", 0, config),
        proven,
        selection.parse_list(priority),
        carried=carried_offset,
        anchor=anchor,
    )
    if config["offset"]:
        _note(f"Regular line resumes at: {config['offset']}")
    else:
        config.pop("offset")


class _PlanAbortedError(Exception):
    pass


def _summary(
    picked: Selection,
    whitelist: str,
    priority: str,
    config: dict[str, str],
    target: str,
) -> None:
    """Args:
    picked: the selection, with its per-run counts.
    whitelist: the whitelist input as dispatched, carried one included.
    priority: the priority line as dispatched.
    config: the dispatch inputs, ``offset`` included.
    target: ``owner/repo@branch`` the dispatch goes to.

    Raises:
        _PlanAbortedError: the planner refused the line before anything was
            printed.
    """
    try:
        planned, discovered = _planned_priority(whitelist, priority, config)
    except SystemExit as exc:
        raise _PlanAbortedError(str(exc)) from exc
    for ref, failed, never in picked.per_run:
        _note(f"Run {ref}: {failed} failed, {never} never deployed")
    _note(f"Priority tokens: {len(priority.split())} (union, deduplicated)")
    _note(f"Priority rows planned: {planned} of {discovered} discovered")
    if not config.get("offset"):
        _note("Regular line starts at the head")
    carried = ", ".join(f"{name}={value}" for name, value in config.items())
    _note(f"Carried configuration: {carried or '(workflow defaults)'}")
    _note(f"Dispatch target: {target}")


def _dispatch(
    whitelist: str,
    priority: str,
    config: dict[str, str],
    repo: str,
    branch: str,
) -> str:
    """Args:
    whitelist: the whitelist input, ``__ALL__`` for every role.
    priority: the priority line as dispatched.
    config: the dispatch inputs.
    repo: ``owner/repo`` the dispatch goes to.
    branch: the branch the run deploys.

    Returns:
        what the dispatch printed.
    """
    if priority:
        label = f"priority {priority}, then the remaining roles"
    elif whitelist == _ALL:
        label = "all roles"
    else:
        label = whitelist
    carried = ", ".join(f"{name}={value}" for name, value in config.items())
    print(f"Triggering {_WORKFLOW} on {repo}@{branch} for: {label}")
    if carried:
        print(f"Carrying over from the source run: {carried}")
    output = runs.dispatch_workflow(
        _WORKFLOW, branch, whitelist, priority=priority, config=config, repo=repo
    )
    print("Dispatched. Watch with: infinito administration deploy ci status")
    return output


def _prepare(
    args: argparse.Namespace,
    sources: list[Source],
    picked: Selection,
    target: str,
) -> tuple[str, str, dict[str, str]] | int:
    """Args:
    args: the parsed arguments.
    sources: the source runs.
    picked: the selection to dispatch.
    target: ``owner/repo@branch`` the dispatch goes to.

    Returns:
        whitelist, priority line and configuration, or the exit status
        :func:`_validated` returns.
    """
    if picked.untriggered:
        _note(f"Priority roles that never deployed: {' '.join(picked.untriggered)}")
    config, carried_offset, carried_whitelist = source_runs.carried(args, sources)
    whitelist = picked.whitelist or carried_whitelist
    line = " ".join(sorted(picked.entries))
    if args.failed is not None:
        whitelist, line = _deployable(whitelist, line, config)
        if not line:
            return _nothing_left()
    with query.memoized(), _seeded(source_runs.seed(sources)):
        priority = _validated(args, whitelist, line, config)
        if isinstance(priority, int):
            return priority
        if args.failed is not None:
            _resume(whitelist, priority, config, sources, carried_offset)
        if args.print_only:
            _summary(picked, whitelist, priority, config, target)
    return whitelist, priority, config


def _nothing_left() -> int:
    _note("Every failed token was dropped; nothing left to retrigger.")
    return NOTHING_FAILED


def _validated(
    args: argparse.Namespace, whitelist: str, priority: str, config: dict[str, str]
) -> str | int:
    """Args:
    args: the parsed arguments.
    whitelist: the whitelist input, ``__ALL__`` for every role.
    priority: the priority line as selected.
    config: the dispatch inputs the axes are resolved from.

    Returns:
        the priority line, repaired under ``--failed``, or ``REFUSED`` when the
        validation refuses the selection, or ``NOTHING_FAILED`` when the
        repair dropped every token.
    """
    validated = "" if whitelist == _ALL else whitelist
    errors, warnings = _problems(validated, priority, config)
    if errors and args.failed is not None:
        priority = _repaired(priority, config)
        if not priority:
            return _nothing_left()
        errors, warnings = _problems(validated, priority, config)
    return REFUSED if _refused(errors, warnings) else priority


def _nothing_failed(sources: list[Source]) -> str:
    """Args:
    sources: the source runs that were read.

    Returns:
        the report that nothing is left to retrigger.
    """
    runs_read = "that run" if len(sources) == 1 else f"those {len(sources)} runs"
    return f"Nothing failed in {runs_read}; not triggering."


def _read(
    args: argparse.Namespace, branch: str, repo: str
) -> tuple[list[Source], Selection] | int:
    """Args:
    args: the parsed arguments.
    branch: the current branch.
    repo: ``owner/repo`` of the current branch.

    Returns:
        the source runs and the selection, or the exit status when no run
        could be read.

    Raises:
        SystemExit, ValueError: without ``--print``, a run that could not be
            read fails exactly as its ``gh`` call or URL did.
    """
    try:
        sources = source_runs.load(args, branch, repo)
        if sources is None:
            return NO_RUN if args.print_only else 1
        return sources, source_runs.select(args, sources)
    except source_runs.SourceError as exc:
        if not args.print_only:
            raise exc.cause from None
        _note(f"error: cannot read run {exc}")
        return SOURCE_FAILED


def _print_line(
    args: argparse.Namespace,
    sources: list[Source],
    picked: Selection,
    target: str,
) -> int:
    """Args:
    args: the parsed arguments.
    sources: the source runs.
    picked: the selection to print.
    target: ``owner/repo@branch`` the dispatch would go to.

    Returns:
        the exit status ``--print`` documents.
    """
    if not picked.entries:
        _note(_nothing_failed(sources))
        return NOTHING_FAILED
    try:
        with contextlib.redirect_stdout(sys.stderr):
            prepared = _prepare(args, sources, picked, target)
    except _PlanAbortedError as exc:
        _note(f"error: the planner aborted on this line: {exc}")
        return PLAN_ABORTED
    if isinstance(prepared, int):
        return prepared
    print(prepared[1])
    return 0


def main(argv: list[str] | None = None) -> int:
    p = cli_args.parser()
    args = p.parse_args(argv)
    cli_args.check(p, args)

    branch = gh.current_branch()
    repo = gh.resolve_repo()
    read = _read(args, branch, repo)
    if isinstance(read, int):
        return read
    sources, picked = read
    target = f"{repo}@{branch}"
    if args.print_only:
        return _print_line(args, sources, picked, target)
    if args.failed is not None and not picked.entries:
        print(_nothing_failed(sources))
        return 0
    prepared = _prepare(args, sources, picked, target)
    if isinstance(prepared, int):
        return 0 if prepared == NOTHING_FAILED else prepared
    output = _dispatch(*prepared, repo, branch)
    if args.ledger:
        entry = ledger.record(
            args.ledger,
            repo=repo,
            branch=branch,
            output=output,
            sources=[source.ref for source in sources],
            tokens=len(prepared[1].split()),
        )
        print(f"Ledger {args.ledger}: {entry['run'] or entry['dispatched']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
