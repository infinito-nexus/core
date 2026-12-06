"""Usage:
python -m cli.meta.ci.baseline [--mode compose|host|swarm ...] <role> [<role> ...]
"""

from __future__ import annotations

import argparse
import sys

from utils.github.variant.baseline import PASS_ONE_ENTRIES, baseline_of, render


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Print the baseline release of each role's migration row, "
        "per deploy mode."
    )
    parser.add_argument("roles", nargs="+")
    parser.add_argument(
        "--mode",
        action="append",
        choices=sorted(PASS_ONE_ENTRIES),
        help="deploy mode to resolve the baseline for; repeatable, every mode "
        "when omitted",
    )
    args = parser.parse_args(argv)
    for role in args.roles:
        for mode in args.mode or sorted(PASS_ONE_ENTRIES):
            print(f"[{mode}] {render(baseline_of(role, mode))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
