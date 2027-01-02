"""Check a run's selection inputs against the branch before anything deploys.

Usage:
  python -m cli.meta.ci.validate [--whitelist "..."] [--priority "..."]
      [--modes auto] [--network auto] [--vpn auto] [--migration auto]
      [--distros "..."] [--filesystem "..."]
      [--architectures "..."]
      [--lifecycles "..."] [--require-discovery]

A selection token names a row that has to exist *on this branch*
(:mod:`utils.github.variant.selection`). Nothing else in the chain can tell
the operator that early: the matrix builder raises on the first bad token, one
per chunk job, so a stale list costs one full CI round per entry and reports
the second problem only after the first is fixed. Every problem is collected
here instead, and the exit code gates the run.

What makes a token bad, in the order this checks it:

* it does not parse, or names a mode or network mode that does not exist;
* it pins a variant the role does not declare (any more): the usual case is a
  list carried over from an older run whose variants have since been renumbered;
* it pins a mode the row cannot take, a network mode the row, the mode or the
  run's own network axis rules out, or a distro, filesystem or architecture
  the run's own pool does not hold.

A token naming a role the discovery query does not return at all is reported
too, but as a warning, whether or not it pins axes: the diff-derived whitelist
legitimately names roles the envelope filters out, and it pins the variants a
change reaches. Role names themselves are checked against `roles/` before the
run starts (scripts/github/resolve/effective_whitelist.sh), so a typo is caught
there rather than swallowed here.

Every role the lifecycle envelope drops is named with its stage in one warning
for both inputs (:mod:`cli.meta.ci.stages`), and every role that needs more
storage than a runner offers in another one (:mod:`cli.meta.ci.storage`). In a
manual run a person named the role, so there it is an error.

``--require-discovery`` makes those warnings errors. It is for a caller that
deploys exactly the row it names, such as ``make swarm-zombie``: there nothing
else can be discovered instead, so the run would only bring a job up to find
it has nothing to deploy.
"""

from __future__ import annotations

import argparse
import sys

from cli.meta.ci import matrix, query, stages, storage
from utils.cache.applications import get_variants
from utils.github.variant import axes, migration, network, pools, selection, vpn
from utils.github.variant.latest import baseline_tag
from utils.roles.display import display_names


def problems(
    tokens: str,
    *,
    modes: tuple[str, ...],
    network_input: str,
    vpn_mode: str,
    distros: tuple[str, ...],
    filesystems: tuple[str, ...],
    architectures: tuple[str, ...] = pools.ARCHITECTURES,
    lifecycles: str,
    label: str,
    priority: bool = False,
    discovered_for: str = "",
    migration_mode: str = "disabled",
) -> tuple[list[str], list[str]]:
    """Every reason the tokens of one input cannot deploy on this branch.

    A token that narrows nothing beyond the role name is answered by existence:
    it asks for the role in whatever axes the rotation picks, so any discovered
    row satisfies it. Rows are keyed by ``(name, variant)`` and a variant is an
    int, so looking such a token up variant-first can only miss, which reported
    every collapsed priority entry as matching nothing and left a role that
    really had no row indistinguishable from one with a full set.

    Args:
        tokens: the raw ``whitelist``/``priority`` value.
        modes: the run's selected deploy modes.
        network_input: the run's network axis.
        vpn_mode: the run's mesh axis.
        distros: the distro pool the run draws from.
        filesystems: the filesystem pool the run draws from.
        architectures: the CPU architecture pool the run draws from; a role
            that declares its own narrows it further.
        lifecycles: the run's lifecycle envelope.
        label: the input's name, for the messages.
        priority: whether the tokens lead the priority line.
        discovered_for: a line holding every role of *tokens*, whose
            discovery is queried instead, so checks of single tokens of one
            line share one query; empty queries *tokens* alone.
        migration_mode: the run's migration axis; ``enabled``, ``latest``
            or ``disabled`` refuses a migration pin that contradicts it.

    Returns:
        ``(errors, warnings)``; every warning names a token whose role the
        run never discovers.
    """
    pins = selection.parse_list(display_names().decode_list(tokens))
    if not pins:
        return [], []
    migrating = migration_mode != "disabled"

    queried = (
        selection.parse_list(display_names().decode_list(discovered_for))
        if discovered_for
        else pins
    )
    discovered = {
        (row["name"], row["variant"]): row
        for row in query.discover_rows(
            modes, whitelist=selection.names(queried), lifecycles=lifecycles
        )
    }
    rows = {key: query.row_modes(row, modes) for key, row in discovered.items()}
    discovered_apps = {app for app, _variant in rows}
    declared = get_variants(readonly=True)
    errors: list[str] = []
    warnings: list[str] = []

    def states_of(app: str, variant: int | None) -> list[str]:
        deployed = matrix.with_deployed_services(discovered[(app, variant)])
        return network.row_states(
            app, variant, declared, pulls_tor=network.row_pulls_tor(deployed)
        )

    def deploys(pin: selection.Pin, variant: int | None) -> bool:
        return bool(
            axes.priority_picks(
                rows[(pin.app, variant)],
                pin_mode=pin.mode,
                pin_network=pin.network,
                pin_vpn=pin.vpn,
                states=states_of(pin.app, variant),
                network_input=network_input,
                vpn_mode=vpn_mode,
            )
        )

    nothing_left = (
        "leaves no (mode, network, mesh) combination to deploy in this run "
        "(the role's reachability or the run's network or mesh axis rules out "
        "every one), so the run would report green for a selection that never ran"
    )
    for pin in pins:
        token = selection.describe(pin)
        if pin.app not in discovered_apps:
            warnings.append(
                f"{label}: {token!r} matches no discovered row "
                f"(no row in this run's mode and lifecycle envelope)"
            )
            continue
        if not pin.pinned:
            if priority and not any(
                deploys(pin, variant) for app, variant in rows if app == pin.app
            ):
                errors.append(f"{label}: {token!r} {nothing_left}")
            continue
        variants = pin.variants or (None,)
        for variant in variants:
            offered = rows.get((pin.app, variant))
            if offered is None:
                count = len(declared.get(pin.app) or [])
                reason = (
                    f"role declares {count} variant(s)"
                    if pin.variants
                    else "no row in this run's mode and lifecycle envelope"
                )
                message = f"{label}: {token!r} matches no discovered row ({reason})"
                (errors if pin.pinned else warnings).append(message)
                continue
            deployed = matrix.with_deployed_services(discovered[(pin.app, variant)])
            variant_csv = "" if variant is None else str(variant)
            try:
                row_architectures = axes.row_architectures(
                    pin.app, architectures, deployed["services"]
                )
                axes.check_pins(
                    pin.app,
                    variant_csv,
                    offered,
                    pin_mode=pin.mode,
                    pin_network=pin.network,
                    pin_distro=pin.distro,
                    pin_filesystem=pin.filesystem,
                    pin_architecture=pin.architecture,
                    pin_vpn=pin.vpn,
                    pin_migration=pin.migration,
                    baselines={
                        mode: baseline_tag(
                            pin.app,
                            mode,
                            pin.architecture,
                            variant_csv,
                            migration_mode=migration_mode,
                        )
                        for mode in offered
                    }
                    if migrating
                    else {},
                    migration_mode=migration_mode,
                    states=states_of(pin.app, variant),
                    network_input=network_input,
                    vpn_mode=vpn_mode,
                    distros=distros,
                    filesystems=filesystems,
                    architectures=row_architectures,
                    pairs=axes.row_pairs(
                        pin.app, distros, row_architectures, deployed["services"]
                    ),
                )
            except SystemExit as refusal:
                errors.append(f"{label}: {token!r} {str(refusal).split(': ', 1)[-1]}")
                continue
            if priority and not deploys(pin, variant):
                errors.append(f"{label}: {token!r} {nothing_left}")
    return errors, warnings


def planner_refusals(
    whitelist: str, priority: str, *, modes: tuple[str, ...], lifecycles: str
) -> list[str]:
    """Args:
        whitelist: whitelist value of the run.
        priority: priority line of the run.
        modes: deploy modes the run draws from.
        lifecycles: lifecycle envelope of the run.

    Returns:
        the planner's refusal as one error, or nothing when it plans the lists.
    """
    if not (whitelist.split() or priority.split()):
        return []
    codec = display_names()
    try:
        matrix.candidates(
            modes=modes,
            whitelist=codec.decode_list(whitelist),
            priority=codec.decode_list(priority),
            lifecycles=lifecycles,
        )
    except SystemExit as refusal:
        return [f"whitelist + priority: the deploy planner refuses them: {refusal}"]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a run's selection inputs against this branch."
    )
    parser.add_argument("--whitelist", default="")
    parser.add_argument("--priority", default="")
    parser.add_argument("--modes", default=query.ALL_MODES)
    parser.add_argument("--network", default=None)
    parser.add_argument("--vpn", default=None)
    parser.add_argument("--migration", default=None)
    parser.add_argument("--distros", default="")
    parser.add_argument("--filesystem", default="")
    parser.add_argument("--architectures", default="")
    parser.add_argument("--lifecycles", default="")
    parser.add_argument(
        "--require-discovery",
        action="store_true",
        help="Fail on a token whose role the run never discovers.",
    )
    args = parser.parse_args(argv)

    modes = query.resolve_modes(args.modes)
    network_input = network.resolve_network_input(args.network)
    vpn_mode = vpn.resolve_vpn_mode(args.vpn)
    distros = pools.resolve_distros(args.distros)
    filesystems = pools.resolve_filesystems(args.filesystem)
    architectures = pools.resolve_architectures(args.architectures)
    migration_mode = migration.resolve_migration_mode(args.migration)

    dropped = stages.dropped(f"{args.priority} {args.whitelist}", args.lifecycles)
    errors: list[str] = []
    warnings: list[str] = []
    with query.memoized():
        for label, tokens in (
            ("whitelist", args.whitelist),
            ("priority", args.priority),
        ):
            found, warned = problems(
                stages.without(tokens, dropped),
                modes=modes,
                network_input=network_input,
                vpn_mode=vpn_mode,
                distros=distros,
                filesystems=filesystems,
                architectures=architectures,
                lifecycles=args.lifecycles,
                label=label,
                priority=label == "priority",
                migration_mode=migration_mode,
            )
            errors += found
            warnings += warned
        if not errors:
            errors = planner_refusals(
                args.whitelist, args.priority, modes=modes, lifecycles=args.lifecycles
            )
    above = storage.dropped(f"{args.priority} {args.whitelist}")
    if stages.manual_run() or args.require_discovery:
        if dropped:
            errors.append(stages.refusal(dropped, args.lifecycles))
        if above:
            errors.append(storage.report(above))
    else:
        if above:
            warnings.insert(0, storage.report(above))
        if dropped:
            warnings.insert(0, stages.report(dropped, args.lifecycles))

    undiscovered: list[str] = []
    if args.require_discovery:
        undiscovered, warnings = warnings, []

    for warning in warnings:
        print(f"::warning::{warning}")
    for error in errors + undiscovered:
        print(f"::error::{error}", file=sys.stderr)
    if errors:
        print(
            f"\n{len(errors)} unusable selection(s). Every one of them would abort a "
            f"chunk's discovery or never deploy, so the run is refused here instead.",
            file=sys.stderr,
        )
    if undiscovered:
        print(
            f"\n{len(undiscovered)} selection(s) name a role this run never "
            f"discovers, so nothing would deploy for them; --require-discovery "
            f"refuses the run here instead.",
            file=sys.stderr,
        )
    if errors or undiscovered:
        return 1
    print("Selection inputs are valid for this branch.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
