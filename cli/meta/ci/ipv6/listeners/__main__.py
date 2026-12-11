from __future__ import annotations

import argparse
import sys

from . import missing_twins, parse


def _build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="python -m cli.meta.ci.ipv6.listeners",
        description=(
            "Fail when a dual-stack container listens on IPv4 without an IPv6 "
            "socket on the same protocol and port. Reads the rows of "
            "ipv6_listeners in scripts/tests/deploy/utils/ipv6.sh on stdin."
        ),
    )


def main(argv: list[str] | None = None) -> int:
    _build_parser().parse_args(argv)
    containers, listeners = parse(sys.stdin)
    for container in sorted(containers):
        own = [str(item) for item in listeners if item.container == container]
        print(f"[listeners] {container}: {', '.join(own) or 'no listener'}")
    missing = missing_twins(listeners)
    for item in missing:
        print(f"[listeners] no IPv6 twin: {item.container} {item}")
    print(
        f"[listeners] {len(containers)} dual-stack containers, "
        f"{len(missing)} IPv4 listeners without an IPv6 twin"
    )
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
