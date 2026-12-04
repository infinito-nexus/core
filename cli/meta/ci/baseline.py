"""Usage:
python -m cli.meta.ci.baseline <role> [<role> ...]
"""

from __future__ import annotations

import argparse
import sys

from utils.github.variant.baseline import baseline_of, render


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Print the baseline release of each role's migration row."
    )
    parser.add_argument("roles", nargs="+")
    args = parser.parse_args(argv)
    for role in args.roles:
        print(render(baseline_of(role)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
