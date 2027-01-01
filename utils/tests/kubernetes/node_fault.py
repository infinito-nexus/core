"""Hit one server of the k3s lab, or undo that.

``utils.roles.db.faults`` calls it as its ``--fault-command``. A server that dies
is cut off first, so ``cut`` keeps the name files that docker writes anew.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from typing import TYPE_CHECKING

from utils.failover.swarm.commands import heal_argv, inject_argv
from utils.tests.swarm.shape import TOPOLOGY_KEY, node_addresses

if TYPE_CHECKING:
    from collections.abc import Mapping

RUN = "run"
HITS = {"kill": "node", "freeze": "hang", "cut": "partition"}
HEALS = {"start": "node", "thaw": "hang", "join": "partition"}
NAME_FILES = ("hosts", "resolv.conf")


def commands(
    action: str, server: str, env: Mapping[str, str], *, runs: bool
) -> list[list[str]]:
    """
    Args:
        action: a key of ``HITS`` or ``HEALS``.
        server: the container of the server.
        env: the environment of the lab, with its names and addresses.
        runs: whether the container runs now.

    Returns:
        The calls of docker, in this order.
    """
    inside = ["docker", "exec", server, "cp"]
    network = env["SWARM_LAB_NETWORK"]
    if action in HITS:
        keep = [[*inside, f"/etc/{name}", f"/root/{name}"] for name in NAME_FILES]
        hit = inject_argv(HITS[action], node=server, network=network)
        return [*(keep if action == "cut" else []), hit]
    prefix = f"{env['SWARM_NAME']}-"
    address = node_addresses(env, env[TOPOLOGY_KEY], prefix=prefix)[server]
    bring_back = [[*inside, f"/root/{name}", f"/etc/{name}"] for name in NAME_FILES]
    healed = heal_argv(HEALS[action], node=server, network=network, ip=address)
    is_new = action == "start" or (action == "join" and runs)
    return [healed, *(bring_back if is_new else [])]


def is_running(server: str) -> bool:
    asked = ["docker", "inspect", "--format={{.State.Running}}", server]
    done = subprocess.run(asked, capture_output=True, text=True, check=True)
    return done.stdout.strip() == "true"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="utils.tests.kubernetes.node_fault", description=__doc__
    )
    parser.add_argument("action", choices=(RUN, *HITS, *HEALS))
    parser.add_argument("server")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.server not in os.environ["SWARM_LAB_NODES"].split():
        parser.error(f"{args.server} is no server of this lab")
    if args.action == RUN:
        call = ["docker", "exec", "--interactive", args.server, *args.command]
        return subprocess.run(call, check=False).returncode
    runs = is_running(args.server)
    for call in commands(args.action, args.server, os.environ, runs=runs):
        subprocess.run(call, check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
