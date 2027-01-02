"""Build the CI deploy matrix of one sweep, chunk by chunk.

Usage:
  python -m cli.meta.ci.matrix (--index N | --priority-chunks
      | --beside FIRST --queue-rows false)
      [--sweep S] [--modes auto]
      [--whitelist "..."] [--named "..."] [--priority "..."] [--lifecycles "..."]
      [--network auto] [--distros "..."] [--filesystem "..."] [--architectures "..."]
      [--migration auto] [--agents-bundle false]

This is the pipeline the deploy jobs discover through, and the single place
the run's shape is decided:

1. Two discovery queries, keeping today's filter semantics: the priority line
   is queried on its own whitelist so priority roles run even when the
   diff-derived whitelist would not have selected them, and the regular line
   is queried on the effective whitelist with the priority rows withdrawn.
   Concatenated, they are the sweep's ordered candidate list. Both lists are
   selection tokens (:mod:`utils.github.variant.selection`): what a token pins
   narrows the row, what it leaves open the line decides as it always did.
2. Every row is assigned its deploy mode, network mode, distro, filesystem and
   CPU architecture by its position in that list (:mod:`utils.github.variant.axes`).
3. The list is cut into chunks with a hard boundary at the
   priority/regular seam (:mod:`cli.meta.ci.chunks`), sized by the run's job
   and queue budget (:mod:`cli.meta.ci.slots`).

``--index`` then prints one chunk as the matrix JSON. Every chunk block runs
the same computation and takes its own slice, so the blocks agree without
passing state between them.

``--priority-chunks`` prints how many leading chunks hold priority rows
instead.

``--beside FIRST`` prints the batches from FIRST on that start together with
batch 0 (:mod:`cli.meta.ci.beside`), ``[]`` when the runner slots do not hold
the whole sweep and the run's other jobs at once. ``--queue-rows true`` lets rows
wait for a runner as long as the last one starts inside the queue window.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import sys

from cli.administration.deploy.development.inventory.planner import (
    plan_dev_inventory_matrix,
)
from cli.meta.ci import agents_parts, beside, chunks, query, slots, stages
from utils.cache.applications import get_variants
from utils.cache.files import PROJECT_ROOT
from utils.github.variant import (
    axes,
    instructions,
    migration,
    network,
    parts,
    pools,
    selection,
    vpn,
)
from utils.roles.display import display_names

DROPPED = ("priority", "id", "covered", "clone", "pinned", "dependencies", "row")
"""Entry keys the plan table reads but the matrix JSON withholds, so a deploy
job cannot reference one: they describe the row's rank, not its deployment."""


def priority_candidates(
    *,
    modes: tuple[str, ...],
    priority: str,
    lifecycles: str,
) -> list[dict]:
    """The priority line's candidate rows, which lead the sweep: queried on
    their own whitelist, each annotated with the modes it offers."""
    leading = selection.parse_list(priority)
    if not leading:
        return []
    return [
        {**row, "priority": True, "modes": query.row_modes(row, modes)}
        for row in selection.apply(
            query.discover_rows(
                modes, whitelist=selection.names(leading), lifecycles=lifecycles
            ),
            leading,
        )
    ]


def candidates(
    *,
    modes: tuple[str, ...],
    whitelist: str,
    priority: str,
    lifecycles: str,
) -> list[dict]:
    """The sweep's ordered candidate rows: priority line first, then the
    regular line, each annotated with the modes it offers and whether it is
    priority."""
    leading = selection.parse_list(priority)
    keep = selection.parse_list(whitelist)
    rows = priority_candidates(modes=modes, priority=priority, lifecycles=lifecycles)
    pinned = {(pin.app, variant) for pin in leading for variant in pin.variants}
    regular = [
        row
        for row in query.discover_rows(
            modes,
            whitelist=selection.names(keep),
            blacklist=selection.names(pin for pin in leading if not pin.variants),
            lifecycles=lifecycles,
        )
        if (row["name"], row.get("variant")) not in pinned
    ]
    unled = [
        pin
        for pin in keep
        if not pin.variants
        or any((pin.app, variant) not in pinned for variant in pin.variants)
    ]
    if keep and not unled:
        return rows
    return rows + [
        {**row, "priority": False, "modes": query.row_modes(row, modes)}
        for row in selection.apply(regular, unled)
    ]


@functools.cache
def deployed_rounds(app: str) -> tuple[tuple[str, ...], ...]:
    """The apps each variant round of *app* deploys."""
    return tuple(
        include
        for _index, _dir, _variants, include, _purge in plan_dev_inventory_matrix(
            roles_dir=str(PROJECT_ROOT / "roles"),
            primary_apps=[app],
            base_inventory_dir="plan",
        )
    )


def with_deployed_services(row: dict) -> dict:
    """*row* with ``services`` narrowed to what its variant deploys, or to the
    round of the agents bundle it runs on
    (:func:`cli.meta.ci.agents_parts.held`)."""
    services = row.get("deployed")
    if services is None:
        services = deployed_rounds(row["name"])[row.get("variant") or 0]
    return {**row, "services": services}


def entries_of(
    *,
    modes: tuple[str, ...],
    whitelist: str,
    priority: str,
    lifecycles: str,
    sweep: int,
    network_input: str,
    vpn_mode: str,
    distros: tuple[str, ...],
    filesystems: tuple[str, ...],
    architectures: tuple[str, ...] = pools.ARCHITECTURES,
    migration_mode: str = "disabled",
    agents_bundle: bool = False,
) -> list[dict[str, str]]:
    """Every candidate row of the sweep, axes assigned, in global order;
    with *agents_bundle* only the rows the agents bundle deploys."""
    rows = candidates(
        modes=modes,
        whitelist=whitelist,
        priority=priority,
        lifecycles=lifecycles,
    )
    return assigned(
        agents_parts.held(rows) if agents_bundle else rows,
        sweep=sweep,
        network_input=network_input,
        vpn_mode=vpn_mode,
        distros=distros,
        filesystems=filesystems,
        architectures=architectures,
        migration_mode=migration_mode,
    )


def assigned(
    rows: list[dict],
    *,
    sweep: int,
    network_input: str,
    vpn_mode: str,
    distros: tuple[str, ...],
    filesystems: tuple[str, ...],
    architectures: tuple[str, ...],
    migration_mode: str = "disabled",
) -> list[dict[str, str]]:
    """*rows* narrowed to the services their variant deploys and assigned their
    axes, in the order given."""
    return axes.assign(
        [with_deployed_services(row) for row in rows],
        sweep=sweep,
        network_input=network_input,
        vpn_mode=vpn_mode,
        distros=distros,
        filesystems=filesystems,
        architectures=architectures,
        variants_per_app=get_variants(),
        migration_mode=migration_mode,
    )


def resolve_offset(raw: int | str | None = None) -> str:
    """The offset a run was given, as written. ``None`` reads
    ``INFINITO_CI_OFFSET``; :func:`offset_index` decides what it means."""
    if raw is None:
        raw = os.environ.get("INFINITO_CI_OFFSET")
    return "" if raw is None else str(raw).strip()


def offset_index(raw: int | str | None, regular: list[dict[str, str]]) -> int:
    """Where the regular chunks start reading.

    A number is that many rows; anything else is a selection token
    (:mod:`utils.github.variant.selection`) and the start is the first regular
    row it names. Resuming at a role beats counting rows by hand: the ranking
    shifts whenever a variant is added, so the index that meant 'carry on
    behind nextcloud' yesterday means something else today, while the token
    still says it.

    Args:
        raw: the ``offset`` input, a count or a token.
        regular: the regular line in ranking order.

    Raises:
        SystemExit: a token that names no regular row. Starting at 0 instead
            would silently redeploy the head an operator meant to skip.
    """
    text = "" if raw is None else str(raw).strip()
    if not text:
        return 0
    if text.lstrip("+-").isdigit():
        return max(int(text), 0)
    pin = selection.parse(text)
    for index, entry in enumerate(regular):
        if selection.covers(pin, entry):
            return index
    raise SystemExit(
        f"offset {selection.describe(pin)!r} names no row of the regular line; "
        f"it is on the priority line, outside the run's filters, or gone"
    )


def chunks_of(
    entries: list[dict[str, str]],
    offset: int | str | None = 0,
    budget: int | None = None,
) -> list[list[dict[str, str]]]:
    """Cut the sweep's entries into its chunks, priority blocks first.

    Chunk 0 holds the head of the ranking unless *offset* moves it; the order
    *inside* a chunk is then sorted
    (:func:`utils.github.variant.axes.sort_key`), so the job list reads by role
    rather than by rank. A swarm row that runs as several jobs is planned
    with all of them or, where the cut falls between them, with none
    (:func:`utils.github.variant.parts.without_lone_parts`).

    Args:
        entries: the sweep's entries, axes assigned.
        offset: where the regular chunks start reading.
        budget: rows the plan may hold in total; ``None`` reads
            :func:`cli.meta.ci.slots.available`, which aborts when the run job
            cap leaves no deploy row."""
    rows = slots.available() if budget is None else budget
    present = {entry["id"] for entry in entries if entry["priority"] != "true"}
    regular = [
        entry
        for entry in entries
        if entry["priority"] != "true" and not instructions.redundant(entry, present)
    ]
    return [
        sorted(chunk, key=axes.sort_key)
        for chunk in parts.without_lone_parts(
            chunks.plan(
                [entry for entry in entries if entry["priority"] == "true"],
                regular,
                size=slots.chunk_size(),
                blocks=slots.chunk_blocks(),
                budget=rows,
                offset=offset_index(offset, regular),
            )
        )
    ]


def priority_chunks(entries: list[dict[str, str]]) -> int:
    """How many chunks of the sweep hold priority rows.

    Args:
        entries: the sweep's entries, axes assigned (:func:`assigned`).

    Returns:
        the count ``n``; chunks ``0`` to ``n - 1`` are the priority chunks,
        which :func:`cli.meta.ci.chunks.plan` puts first and never mixes,
        counted within the deploy rows the run job cap leaves; ``0`` when the
        cap leaves none.
    """
    return len(
        chunks_of(
            [entry for entry in entries if entry["priority"] == "true"],
            budget=max(slots.deploy_rows(), 0),
        )
    )


def batches_beside(
    entries: list[dict[str, str]], first: int, *, queue_rows: bool
) -> list[dict[str, str]]:
    """
    Args:
        entries: the sweep's entries, axes assigned (:func:`assigned`).
        first: lowest batch index the run deploys.
        queue_rows: whether rows may wait for a runner, up to the waves the
            queue window affords (:func:`cli.meta.ci.slots.waves`).

    Returns:
        The batches that start together with batch 0
        (:func:`cli.meta.ci.beside.batches`), counted within the deploy rows
        the run job cap leaves and from the head of the ranking, so a run
        with an offset needs at most the places this assumes.
    """
    plan = chunks_of(entries, budget=max(slots.deploy_rows(), 0))
    return beside.batches(
        sum(len(chunk) for chunk in plan),
        places=slots.parallel_rows() * (slots.waves() if queue_rows else 1),
        blocks=slots.chunk_blocks(),
        first=first,
        starred=priority_chunks(entries),
    )


def build_sweep(
    *,
    modes: tuple[str, ...],
    whitelist: str,
    priority: str,
    lifecycles: str,
    sweep: int,
    network_input: str,
    vpn_mode: str,
    distros: tuple[str, ...],
    filesystems: tuple[str, ...],
    architectures: tuple[str, ...] = pools.ARCHITECTURES,
    offset: int = 0,
    migration_mode: str = "disabled",
    agents_bundle: bool = False,
) -> list[list[dict[str, str]]]:
    """Every chunk of the sweep, priority blocks first."""
    return chunks_of(
        entries_of(
            modes=modes,
            whitelist=whitelist,
            priority=priority,
            lifecycles=lifecycles,
            sweep=sweep,
            network_input=network_input,
            vpn_mode=vpn_mode,
            distros=distros,
            filesystems=filesystems,
            architectures=architectures,
            migration_mode=migration_mode,
            agents_bundle=agents_bundle,
        ),
        offset,
    )


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build the CI deploy matrix of one sweep chunk."
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--index", type=int)
    target.add_argument("--priority-chunks", action="store_true")
    target.add_argument("--beside", type=int, metavar="FIRST")
    parser.add_argument("--queue-rows", choices=("true", "false"))
    parser.add_argument("--sweep", type=int, default=None)
    parser.add_argument("--modes", default=query.ALL_MODES)
    parser.add_argument("--whitelist", default="")
    parser.add_argument(
        "--named",
        default="",
        help=(
            "The whitelist as a person typed it, empty when the diff supplied "
            "it. A manual run aborts on a role that is named here or on the "
            "priority line and that --lifecycles leaves out."
        ),
    )
    parser.add_argument("--priority", default="")
    parser.add_argument("--lifecycles", default="")
    parser.add_argument("--network", default=None)
    parser.add_argument("--vpn", default=None)
    parser.add_argument("--migration", default=None)
    parser.add_argument("--distros", default="")
    parser.add_argument("--filesystem", default="")
    parser.add_argument("--architectures", default="")
    parser.add_argument("--offset", default=None)
    parser.add_argument(
        "--agents-bundle",
        choices=("true", "false"),
        default="false",
        help=(
            "true keeps the rows a part of the agents bundle deploys and names "
            "that part in each; a row outside of the bundle that --named or "
            "--priority names aborts."
        ),
    )
    args = parser.parse_args(argv)
    if args.beside is not None and args.queue_rows is None:
        parser.error("--beside needs --queue-rows true or false")
    return args


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    codec = display_names()
    if args.lifecycles.strip():
        os.environ["INFINITO_LIFECYCLES"] = args.lifecycles

    modes = query.resolve_modes(args.modes)
    priority = codec.decode_list(args.priority)
    if stages.manual_run():
        stages.refuse(f"{priority} {args.named}", args.lifecycles)
    chosen = {
        "sweep": axes.resolve_sweep() if args.sweep is None else args.sweep,
        "network_input": network.resolve_network_input(args.network),
        "vpn_mode": vpn.resolve_vpn_mode(args.vpn),
        "migration_mode": migration.resolve_migration_mode(args.migration),
        "distros": pools.resolve_distros(args.distros),
        "filesystems": pools.resolve_filesystems(args.filesystem),
        "architectures": pools.resolve_architectures(args.architectures),
    }
    if args.priority_chunks:
        candidates = priority_candidates(
            modes=modes, priority=priority, lifecycles=args.lifecycles
        )
        print(priority_chunks(assigned(candidates, **chosen)))
        return 0
    run = {
        "modes": modes,
        "whitelist": codec.decode_list(args.whitelist),
        "priority": priority,
        "lifecycles": args.lifecycles,
        **chosen,
    }
    if args.agents_bundle == "true":
        for tokens in (codec.decode_list(args.named), priority):
            agents_parts.refuse(tokens)
        run["agents_bundle"] = True
    if args.beside is not None:
        named = batches_beside(
            entries_of(**run), args.beside, queue_rows=args.queue_rows == "true"
        )
        print(json.dumps(named))
        return 0
    plan = build_sweep(**run, offset=resolve_offset(args.offset))
    chunk = plan[args.index] if 0 <= args.index < len(plan) else []
    if args.agents_bundle == "true":
        chunk = agents_parts.placed(chunk)
    print(json.dumps([{k: v for k, v in e.items() if k not in DROPPED} for e in chunk]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
