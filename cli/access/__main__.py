#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from utils.meta.scan import ROLES_DIR

from .model import EDGE_GROUP, AccessRefusedError
from .plan import (
    add_source,
    add_to_class,
    remove_from_class,
    remove_source,
    set_route,
    show_lines,
)
from .read import edge_hosts, host_vars_dirs, load_inventory, read_state
from .write import write_state


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Manage access sources, classes and route classes in the host_vars "
            f"of every {EDGE_GROUP} host."
        ),
        epilog=(
            "Writes round-trip, so comments and vault tags survive, and only the "
            "hosts whose value changes, each through a synced staging file renamed "
            "into place. Refuses, writing nothing, when Ansible reads an edge host's "
            "host_vars from anything but <host>.yml alone (a <host>/ directory or a "
            "<host>.yaml or <host>.json beside or instead of it, or host_vars of the "
            "host under another --inventory), when another inventory level decides "
            "an access key or an owned key is not effective, when a vars file holds "
            "a source or class name or class member Ansible reads as a boolean or "
            "null, when a vars file or access key is vault-encrypted or templated, when the edge hosts disagree, or when a staging file of an "
            "earlier run is left. A verb is refused, exit 1, for a built-in source "
            "name, a source name outside ^[a-z][a-z0-9-]*$, a class name outside "
            "^[a-z][a-z0-9_]*$, a YAML 1.1 bool word (yes, no, on, off, true, "
            "false; y and n stay valid) as either name, a CIDR with host bits, an unknown source, role, "
            "route or class, a source a class still names, a class a route or port "
            "still names, or an emptied default class. A symlinked --inventory "
            "counts from the link's own directory, as in Ansible. show marks a class holding "
            "docker '(+ docker read at deploy)' and one holding tor "
            "'(+ onion listener)'. Takes no lock: of two concurrent runs the later "
            "rename wins. The next deploy reloads OpenResty where access.conf "
            "changed; in swarm the OpenResty replica must run on the edge node."
        ),
    )
    parser.add_argument(
        "--inventory", action="append", required=True, help="inventory file; repeatable"
    )
    parser.add_argument(
        "--host-vars-dir",
        required=True,
        help="directory holding one <host>.yml per host",
    )
    verbs = parser.add_subparsers(dest="verb", required=True)

    source = verbs.add_parser("source", help="add or remove an operator source")
    source_verbs = source.add_subparsers(dest="action", required=True)
    add = source_verbs.add_parser("add", help="add or replace a source")
    add.add_argument("name")
    add.add_argument("cidrs", nargs="+")
    remove = source_verbs.add_parser("remove", help="remove a source no class names")
    remove.add_argument("name")

    klass = verbs.add_parser("class", help="add a source to a class or remove it")
    klass.add_argument("name")
    change = klass.add_mutually_exclusive_group(required=True)
    change.add_argument("--add", metavar="SOURCE")
    change.add_argument("--remove", metavar="SOURCE")

    route = verbs.add_parser("route", help="set the class of a declared route")
    route.add_argument("role")
    route.add_argument("name")
    route.add_argument("klass", metavar="class")

    show = verbs.add_parser("show", help="print each class and each route")
    show.add_argument("--role")
    return parser


def apply(args: argparse.Namespace, state):
    """
    Args:
        args: the parsed command line.
        state: the access state read from the inventory.

    Returns:
        The state the verb of ``args`` produces.
    """
    if args.verb == "source" and args.action == "add":
        return add_source(state, args.name, args.cidrs)
    if args.verb == "source":
        return remove_source(state, args.name)
    if args.verb == "class" and args.add:
        return add_to_class(state, args.name, args.add)
    if args.verb == "class":
        return remove_from_class(state, args.name, args.remove, ROLES_DIR)
    return set_route(state, args.role, args.name, args.klass, ROLES_DIR)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    host_vars_dir = Path(args.host_vars_dir).resolve()
    inventories = [Path(os.path.abspath(entry)) for entry in args.inventory]  # noqa: PTH100
    readable = host_vars_dirs(inventories)
    if host_vars_dir not in readable:
        print(
            f"[REFUSED] {host_vars_dir} is not a host_vars directory Ansible reads "
            f"for {', '.join(map(str, inventories))}",
            file=sys.stderr,
        )
        return 1
    try:
        loaded = load_inventory(inventories)
    except AccessRefusedError as error:
        print(f"[FATAL] {error}", file=sys.stderr)
        return 1
    hosts = edge_hosts(loaded, EDGE_GROUP)
    if not hosts:
        print(f"[FATAL] no host in group {EDGE_GROUP}", file=sys.stderr)
        return 1
    try:
        state = read_state(host_vars_dir, readable, hosts, loaded)
    except AccessRefusedError as error:
        print(f"[REFUSED] {error}", file=sys.stderr)
        return 1
    if args.verb == "show":
        try:
            print("\n".join(show_lines(state, args.role, ROLES_DIR)))
        except AccessRefusedError as error:
            print(f"[FATAL] {error}", file=sys.stderr)
            return 1
        return 0
    try:
        written = write_state(host_vars_dir, hosts, state, apply(args, state))
    except AccessRefusedError as error:
        print(f"[REFUSED] {error}", file=sys.stderr)
        return 1
    for path in written:
        print(f"[INFO] wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
