"""Usage:
python -P cli/meta/ci/baseline_plan.py --root <baseline checkout> --app <role>
    --variant <index or empty> --network <node network mode or empty>
    --inherited "<disable tokens of the tree under test>"

Migration pass 1 deploys a baseline release with its own tooling, so the roles
that deploy takes in are the ones the baseline's own dependency closure and
reachability rules decide. This script runs the baseline's planner on the
baseline checkout and prints the ``disable`` tokens its deploy of the row needs.

Returns:
    0 with the tokens on stdout, :data:`UNOFFERED` when the baseline serves the
    row in no node network mode named ``--network``.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

UNOFFERED = 3

PLANNER_FILE = Path("utils") / "github" / "variant" / "network.py"

_SEPARATORS = re.compile(r"[\s,]+")


class Planner(NamedTuple):
    """Attributes:
    rounds: the apps each variant round of a role deploys.
    states: the node network modes a row can be served in, from its app, its
        variant index and the apps it deploys.
    disabled: the ``disable`` tokens of a row, from its node network mode and
        the apps it deploys.
    """

    rounds: Callable[[str], Sequence[Sequence[str]]]
    states: Callable[[str, int | None, Sequence[str]], Sequence[str]]
    disabled: Callable[[str, Sequence[str]], str]


def tokens(text: str) -> list[str]:
    return [token for token in _SEPARATORS.split(text) if token]


def plan(
    app: str, variant: int | None, network: str, inherited: str, planner: Planner
) -> str | None:
    """Args:
        app: the role of the row.
        variant: its variant index, ``None`` for a role declaring none.
        network: its node network mode.
        inherited: the ``disable`` tokens the tree under test computed.
        planner: the baseline's planner.

    Returns:
        *inherited* joined with the tokens the baseline disables for the apps
        its own variant round deploys, ``None`` when the baseline cannot serve
        the row in *network*.
    """
    services = planner.rounds(app)[variant or 0]
    if network not in planner.states(app, variant, services):
        return None
    merged = [*tokens(inherited), *tokens(planner.disabled(network, services))]
    return " ".join(dict.fromkeys(merged))


def baseline_planner(root: Path) -> Planner | None:
    """Args:
        root: the baseline checkout, already first on ``sys.path``.

    Returns:
        its planner, ``None`` for a release older than the network axis.
    """
    if not (root / PLANNER_FILE).is_file():
        return None
    from cli.meta.ci.matrix import deployed_rounds
    from utils.cache.applications import get_variants
    from utils.github.variant import network

    def states(app: str, variant: int | None, services: Sequence[str]) -> Sequence[str]:
        return network.row_states(
            app,
            variant,
            get_variants(),
            pulls_tor=network.row_pulls_tor({"services": services}),
        )

    return Planner(deployed_rounds, states, network.disabled_services)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Print the disable tokens a baseline deploys a migration row with."
    )
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--app", required=True)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--network", required=True)
    parser.add_argument("--inherited", required=True)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    sys.path.insert(0, str(root))
    planner = baseline_planner(root)
    if planner is None or not args.network:
        print(" ".join(tokens(args.inherited)))
        return 0
    variant = int(args.variant) if args.variant else None
    merged = plan(args.app, variant, args.network, args.inherited, planner)
    if merged is None:
        print(
            f"the baseline's own rules serve {args.app} on no '{args.network}' node",
            file=sys.stderr,
        )
        return UNOFFERED
    print(merged)
    return 0


if __name__ == "__main__":
    sys.exit(main())
