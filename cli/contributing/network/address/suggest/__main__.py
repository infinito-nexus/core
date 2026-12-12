#!/usr/bin/env python3
"""Suggest the next free role network indexes based on the live role tree.

Walks every ``roles/*/meta/networks.yml``, collects the occupied
``local.index`` values and proposes the lowest free ones. An index is one
/24 slot of ``NETWORK_ROLE_INDEX_POOL``; ``--clients`` picks the longest
prefix inside that slot that still fits the requested client count.

Usage:

  cli contributing network address suggest --clients 14 --count 2
  cli contributing network address suggest --clients 254 --count 1
"""

from __future__ import annotations

import argparse
import sys

from utils.meta.scan import iter_indexes
from utils.networks.plan import IPV4_SLOT_PREFIX, role_index_pool, slot_count

_PREFIX_THRESHOLDS: tuple[tuple[int, int], ...] = (
    (2, 30),
    (6, 29),
    (14, 28),
    (30, 27),
    (62, 26),
    (126, 25),
    (254, IPV4_SLOT_PREFIX),
)


def smallest_prefix(clients: int) -> int:
    """The longest prefix whose network holds ``clients`` usable addresses.

    Args:
        clients: the minimum number of usable addresses.

    Raises:
        SystemExit: ``clients`` is below 1 or above one /24 slot.
    """
    if clients < 1:
        raise SystemExit("--clients must be >= 1")
    for max_clients, prefix in _PREFIX_THRESHOLDS:
        if clients <= max_clients:
            return prefix
    raise SystemExit(
        f"--clients {clients} exceeds one /{IPV4_SLOT_PREFIX} index slot; split "
        "the role onto more networks."
    )


def suggest_indexes(count: int, used: set[int], slots: int) -> list[int]:
    """The ``count`` lowest indexes nobody holds.

    Args:
        count: how many indexes to return.
        used: the indexes already declared.
        slots: how many indexes the pool holds.

    Raises:
        SystemExit: fewer than ``count`` indexes are free.
    """
    free = [index for index in range(slots) if index not in used][:count]
    if len(free) < count:
        raise SystemExit(f"only {len(free)} of {slots} indexes are free")
    return free


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cli contributing network address suggest",
        description=(
            "Suggest the next free role network indexes. Each index is one "
            "/24 slot of NETWORK_ROLE_INDEX_POOL and one /64 of the role /52; "
            "--clients picks a longer IPv4 prefix inside the slot when fewer "
            "addresses suffice."
        ),
    )
    parser.add_argument(
        "--clients",
        type=int,
        required=True,
        help="minimum number of usable client IPs the network must fit.",
    )
    parser.add_argument(
        "--count",
        type=int,
        required=True,
        help="how many free indexes to return.",
    )
    args = parser.parse_args(argv)
    if args.count < 1:
        raise SystemExit("--count must be >= 1")

    prefix = smallest_prefix(args.clients)
    slots = slot_count(role_index_pool())
    for index in suggest_indexes(
        args.count, {index for _role, index in iter_indexes()}, slots
    ):
        line = f"index: {index}"
        if prefix != IPV4_SLOT_PREFIX:
            line += f"  prefixlen: {prefix}"
        print(line)
    sys.stderr.write(f"# clients={args.clients} prefix=/{prefix} slots={slots}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
