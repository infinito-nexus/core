from __future__ import annotations

import argparse

from cli.meta.ci.ipv6.reachability import run

from . import edge_ports, probe


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m cli.meta.ci.ipv6.portscan",
        description=(
            "Fail when the infinito container serves a port on its IPv6 address "
            "of the outer network that it does not serve on its IPv4 address, "
            "or a port of the local band on IPv6."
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
        help="The image of the client, a Python.",
    )
    p.add_argument(
        "--edge",
        action="store_true",
        help=(
            "The container is a Swarm manager whose edge publishes its public "
            "ports in mode: host; each must be open on both addresses."
        ),
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    report = probe(
        run, args.container, args.client, edge_ports() if args.edge else frozenset()
    )
    for address in (report.ipv4, report.ipv6):
        ports = " ".join(map(str, sorted(report.tcp[address]))) or "none"
        print(f"[portscan] tcp open on {address}: {ports}")
    for port, states in sorted(report.udp.items()):
        print(
            f"[portscan] udp {port}: {report.ipv4} {states[report.ipv4]}, "
            f"{report.ipv6} {states[report.ipv6]}"
        )
    failures = report.failures
    for failure in failures:
        print(f"[portscan] FAILED {failure}")
    print(
        f"[portscan] {len(report.tcp[report.ipv4])} TCP ports open on IPv4, "
        f"{len(report.tcp[report.ipv6])} on IPv6, {len(report.udp)} UDP ports "
        f"probed, {len(failures)} failed"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
