from __future__ import annotations

import argparse

from cli.meta.ci.ipv6.reachability import run

from . import SMTP_PORT, STAGES, probe, publishers


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m cli.meta.ci.ipv6.relay",
        description=(
            "Fail when a client outside every role network relays mail through "
            "an SMTP port published on IPv6."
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
        help="The image of the client, a Python with smtplib.",
    )
    p.add_argument(
        "--recipient",
        required=True,
        help="An address in a resolvable domain that no role hosts.",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    sessions = probe(
        run,
        args.container,
        publishers(run, args.container),
        args.client,
        args.recipient,
    )
    for item in sessions:
        dialogue = ", ".join(
            f"{stage} {reply}"
            for stage, reply in zip(STAGES, item.replies, strict=False)
        )
        verdict = f"FAILED {item.failure}" if item.failure else "refused"
        print(
            f"[relay] {item.container} [{item.address}]:{SMTP_PORT} "
            f"{dialogue}: {verdict}"
        )
    failed = sum(bool(item.failure) for item in sessions)
    print(f"[relay] {len(sessions)} SMTP publishes on IPv6, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
