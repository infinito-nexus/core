"""Usage:
python -m cli.meta.ci.baseline [--mode compose|host|swarm ...]
    [--architecture amd64|arm64 ...] [--variant <i>[,<j>...]] [--latest]
    <role> [<role> ...]
"""

from __future__ import annotations

import argparse
import sys

from utils.github.variant.baseline import PASS_ONE_ENTRIES, render
from utils.github.variant.latest import baselines_for
from utils.github.variant.pools import ARCHITECTURES


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Print the baseline release of each role's migration row, "
        "per deploy mode and CPU architecture."
    )
    parser.add_argument("roles", nargs="+")
    parser.add_argument(
        "--mode",
        action="append",
        choices=sorted(PASS_ONE_ENTRIES),
        help="deploy mode to resolve the baseline for; repeatable, every mode "
        "when omitted",
    )
    parser.add_argument(
        "--architecture",
        action="append",
        choices=ARCHITECTURES,
        help="CPU architecture to resolve the baseline for; repeatable, every "
        "architecture when omitted",
    )
    parser.add_argument(
        "--variant",
        default="",
        help="comma-separated variant indices of the row; only a release "
        "declaring each of them is a candidate. Every release when omitted",
    )
    parser.add_argument(
        "--latest",
        action="store_true",
        help="resolve the newest release instead, as a run with migration "
        "'latest' does",
    )
    args = parser.parse_args(argv)
    baselines = baselines_for("latest" if args.latest else "enabled")
    suffix = f"#{args.variant}" if args.variant else ""
    for role in args.roles:
        for mode in args.mode or sorted(PASS_ONE_ENTRIES):
            for architecture in args.architecture or ARCHITECTURES:
                print(
                    f"[{mode}:{architecture}{suffix}] "
                    f"{render(baselines(role, mode, architecture, args.variant))}"
                )
    return 0


if __name__ == "__main__":
    sys.exit(main())
