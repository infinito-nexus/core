"""Hand the manager's host_vars to the other swarm nodes of a round.

A node that has no host_vars yet gets a copy of the manager's. A node that
already has one, as on the upgrade pass of a migration row, keeps the
transport and mesh identity it owns, so it is still reached on its own
address with its own key.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from cli.administration.inventory.mesh.owned import adopt_host_owned
from cli.administration.inventory.mesh.write import host_vars_path
from cli.administration.inventory.ruamel_io import dump_document, load_document


def hand_down(host_vars_dir: Path, manager: str, nodes: list[str]) -> None:
    """Args:
        host_vars_dir: the round's host_vars directory.
        manager: the node whose host_vars every other node starts from.
        nodes: the nodes that get it.

    Raises:
        SystemExit: the manager has no host_vars.
    """
    source = host_vars_path(host_vars_dir, manager)
    if not source.is_file():
        raise SystemExit(f"no host_vars of the manager at {source}")
    for node in nodes:
        target = host_vars_path(host_vars_dir, node)
        if not target.exists():
            shutil.copy(source, target)
            continue
        document = load_document(source)
        adopt_host_owned(document, load_document(target))
        dump_document(target, document)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="utils.tests.swarm.write.node_vars",
        description="Write the manager's host_vars to every other node of the "
        "round; a node with host_vars of its own keeps its transport and mesh "
        "identity.",
    )
    parser.add_argument("host_vars_dir", type=Path)
    parser.add_argument("manager")
    parser.add_argument("nodes", nargs="+")
    args = parser.parse_args(argv)
    hand_down(args.host_vars_dir, args.manager, args.nodes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
