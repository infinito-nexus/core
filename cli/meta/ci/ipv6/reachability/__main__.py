from __future__ import annotations

import argparse

from . import probe, run, sweep, targets


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m cli.meta.ci.ipv6.reachability",
        description=(
            "Fail when a glibc client does not reach a dual-stack container "
            "over its IPv6 /64, a musl client not over its IPv4 subnet, or a "
            "port the container serves over IPv6 refuses an IPv4 connect."
        ),
    )
    p.add_argument(
        "--container",
        required=True,
        help="The infinito container whose inner Docker holds the stacks.",
    )
    p.add_argument(
        "--glibc-client",
        required=True,
        help="The image of the glibc client, a Debian Python.",
    )
    p.add_argument(
        "--musl-client",
        required=True,
        help="The image of the musl client, an Alpine Python.",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    found = targets(run, args.container)
    results = [
        item
        for target in found
        for item in (
            *probe(run, args.container, target, args.glibc_client, args.musl_client),
            *sweep(run, args.container, target, args.musl_client),
        )
    ]
    for item in results:
        outcome = "ok" if item.ok else f"FAILED {item.error}".rstrip()
        print(
            f"[reachability] {item.target.network}: {item.client} -> "
            f"{item.target.container}:{item.port} via "
            f"{item.address or '-'} {outcome}"
        )
    failed = sum(not item.ok for item in results)
    print(
        f"[reachability] {len(found)} dual-stack containers, "
        f"{len(results)} probes, {failed} failed"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
