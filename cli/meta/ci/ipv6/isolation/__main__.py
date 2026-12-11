from __future__ import annotations

import argparse

from cli.meta.ci.ipv6.reachability import run

from . import probe, targets


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m cli.meta.ci.ipv6.isolation",
        description=(
            "Fail when another host reaches a port of a dual-stack container "
            "without an IPv6 publish over its ULA through an injected route."
        ),
    )
    p.add_argument(
        "--container",
        required=True,
        help="The infinito container whose inner Docker holds the stacks.",
    )
    p.add_argument(
        "--client",
        required=True,
        help="The image of the attacker and the local control, an Alpine Python.",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    results = probe(run, args.container, targets(run, args.container), args.client)
    for item in results:
        target = item.target
        verdict = f"FAILED {item.failure}" if item.failure else "isolated"
        print(
            f"[isolation] {target.network}: {target.container} "
            f"[{target.address}]:{target.port} attack {item.attack}, "
            f"local {item.local}, gateway [{target.gateway}]:{item.control_port} "
            f"{item.gateway}: {verdict}"
        )
    failed = sum(bool(item.failure) for item in results)
    print(f"[isolation] {len(results)} ports without an IPv6 publish, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
