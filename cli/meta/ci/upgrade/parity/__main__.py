from __future__ import annotations

import argparse
import ipaddress
import sys
from collections import Counter
from pathlib import Path

from utils.networks.plan import role_index_pool

from .allow import allowance_for, read_allowances
from .diffs import FileChange, read_changes, with_stack_files
from .scheme import declared_moves, into_pool, moves, read_networks, translate

SHOWN = 10


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m cli.meta.ci.upgrade.parity",
        description=(
            "Fail when this commit's deploy over the release rewrote a rendered "
            "file beyond the subnet moves and the allowlisted changes. Prints "
            "paths, counts and line numbers, never a line's content."
        ),
    )
    p.add_argument("--log", required=True, help="Output of this commit's deploy.")
    p.add_argument(
        "--networks-before",
        required=True,
        help="Network listing after the release deploy.",
    )
    p.add_argument(
        "--networks-after",
        required=True,
        help="Network listing after this commit's deploy.",
    )
    p.add_argument("--allow", required=True, help="Allowlist YAML.")
    p.add_argument(
        "--stacks-before",
        help=(
            "Swarm only: one directory per node holding its stack files under "
            "their absolute paths after the release deploy."
        ),
    )
    p.add_argument(
        "--stacks-after",
        help="Swarm only: the same after this commit's deploy.",
    )
    return p


def _size(change: FileChange) -> int:
    return sum(len(n) for n in change.removed.values()) + sum(
        len(n) for n in change.added.values()
    )


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if bool(args.stacks_before) != bool(args.stacks_after):
        parser.error("--stacks-before and --stacks-after go together")
    changes = read_changes(args.log)
    if changes is None:
        print(f"[parity] {args.log} holds no sync pass to compare", file=sys.stderr)
        return 1
    if args.stacks_before:
        changes = with_stack_files(
            changes, Path(args.stacks_before), Path(args.stacks_after)
        )
    along = into_pool(
        moves(read_networks(args.networks_before), read_networks(args.networks_after))
        + declared_moves(changes),
        ipaddress.IPv4Network(role_index_pool()),
    )
    allowances = read_allowances(args.allow)
    for old, new in along:
        print(f"[parity] subnet moved: {old} -> {new}")

    unexplained = 0
    for path in sorted(changes):
        change = changes[path]
        total = _size(change)
        change.cancel()
        restored = total - _size(change)
        change.cancel(lambda text: translate(text, along))
        scheme = total - restored - _size(change)
        kinds: Counter = Counter()
        open_lines = []
        for sign, text, number in change.remaining():
            allowance = allowance_for(path, sign, text, allowances)
            if allowance:
                kinds[allowance.kind] += 1
            else:
                open_lines.append((sign, number))
        unexplained += len(open_lines)
        allowed = "".join(f", {count} {kind}" for kind, count in sorted(kinds.items()))
        print(
            f"[parity] {path}: {total} changed lines, {restored} restored or "
            f"reordered, {scheme} address scheme{allowed}, "
            f"{len(open_lines)} unexplained"
        )
        for side in "-+":
            numbers = [str(n) for sign, n in open_lines if sign == side]
            if numbers:
                more = (
                    f" and {len(numbers) - SHOWN} more" if len(numbers) > SHOWN else ""
                )
                print(
                    f"[parity]   unexplained {side} at {change.where} "
                    f"{', '.join(numbers[:SHOWN])}{more}"
                )

    print(
        f"[parity] {len(changes)} rendered files changed, {unexplained} unexplained lines"
    )
    return 1 if unexplained else 0


if __name__ == "__main__":
    raise SystemExit(main())
