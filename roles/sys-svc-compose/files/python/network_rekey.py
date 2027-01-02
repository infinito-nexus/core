#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ipaddress
import json
import subprocess
import sys
from collections.abc import Callable
from typing import Any

Runner = Callable[[list[str]], str]

CONFIG_HASH_LABEL = "com.docker.compose.config-hash"


def endpoint(network: str, member: str, run: Runner) -> dict[str, Any]:
    """
    Args:
        network: the network's name.
        member: id of a container attached to it.
        run: executes a command and returns its stdout.

    Returns:
        The settings the container carries on that network.
    """
    networks = run(
        [
            "container",
            "inspect",
            "--type",
            "container",
            "--format",
            "{{json .NetworkSettings.Networks}}",
            member,
        ]
    )
    return json.loads(networks)[network]


def subnets_of(create: list[str]) -> list[str]:
    """
    Args:
        create: a ``container network create`` command.

    Returns:
        The value of every ``--subnet`` in it.
    """
    return [
        create[position + 1]
        for position, flag in enumerate(create)
        if flag == "--subnet"
    ]


def moved_address(address: str, old: list[str], new: list[str]) -> str:
    """
    Args:
        address: the fixed address of a container on the network.
        old: the subnets the network holds now.
        new: the subnets it is created with.

    Returns:
        The address at the same place in the new subnet of its family, the
        address itself when it lies in none of the old ones, and an empty
        string when the new network has no such place.
    """
    fixed = ipaddress.ip_address(address)
    sources = [net for net in map(ipaddress.ip_network, old) if fixed in net]
    if not sources:
        return address
    offset = int(fixed) - int(sources[0].network_address)
    for target in map(ipaddress.ip_network, new):
        if target.version == fixed.version and offset < target.num_addresses:
            return str(target[offset])
    return ""


def moved_settings(
    settings: dict[str, Any], old: list[str], new: list[str]
) -> dict[str, Any]:
    """
    Args:
        settings: :func:`endpoint` of a container.
        old: the subnets the network holds now.
        new: the subnets it is created with.

    Returns:
        The settings with every fixed address moved by :func:`moved_address`.
    """
    ipam = {
        key: moved_address(value, old, new)
        if key.startswith("IPv") and value
        else value
        for key, value in (settings["IPAMConfig"] or {}).items()
    }
    return {**settings, "IPAMConfig": ipam}


def connect_argv(network: str, member: str, settings: dict[str, Any]) -> list[str]:
    """
    Args:
        network: the network's name.
        member: id of the container to attach.
        settings: :func:`endpoint` of the container before it was detached.

    Returns:
        The command that attaches it again under its names, fixed addresses
        and endpoint options.
    """
    argv = ["container", "network", "connect"]
    for alias in settings["Aliases"] or []:
        argv += ["--alias", alias]
    ipam = settings["IPAMConfig"] or {}
    if ipam.get("IPv4Address"):
        argv += ["--ip", ipam["IPv4Address"]]
    if ipam.get("IPv6Address"):
        argv += ["--ip6", ipam["IPv6Address"]]
    for key, value in (settings["DriverOpts"] or {}).items():
        argv += ["--driver-opt", f"{key}={value}"]
    return [*argv, network, member]


def inspect(network: str, run: Runner) -> dict[str, Any]:
    """
    Args:
        network: the network's name.
        run: executes a command and returns its stdout.

    Returns:
        Its ``container network inspect`` object.
    """
    return json.loads(
        run(["container", "network", "inspect", "--format", "{{json .}}", network])
    )


def resubnet_argv(network: str, subnets: list[str], run: Runner) -> list[str]:
    """
    Args:
        network: the network's name.
        subnets: the subnets it moves to.
        run: executes a command and returns its stdout.

    Returns:
        The command that creates it on ``subnets`` with the labels and
        options it carries now. The hash of the compose file that made it is
        left out, because compose removes a network whose hash differs from
        the file it reads.
    """
    state = inspect(network, run)
    labels = {
        key: value
        for key, value in (state["Labels"] or {}).items()
        if key != CONFIG_HASH_LABEL
    }
    return _create_argv(
        network,
        {
            **state,
            "EnableIPv6": any(":" in subnet for subnet in subnets),
            "IPAM": {"Config": [{"Subnet": subnet} for subnet in subnets]},
            "Labels": labels,
        },
    )


def restore_argv(network: str, run: Runner) -> list[str]:
    """
    Args:
        network: the network's name.
        run: executes a command and returns its stdout.

    Returns:
        The command that creates the network with the families, subnets,
        labels and options it carries now.
    """
    return _create_argv(network, inspect(network, run))


def _create_argv(network: str, state: dict[str, Any]) -> list[str]:
    argv = ["container", "network", "create"]
    if state["EnableIPv6"]:
        argv.append("--ipv6")
    for config in state["IPAM"]["Config"] or []:
        argv += ["--subnet", config["Subnet"]]
    for flag, values in (("--label", state["Labels"]), ("--opt", state["Options"])):
        for key, value in (values or {}).items():
            argv += [flag, f"{key}={value}"]
    return [*argv, network]


def attempt(commands: list[list[str]], run: Runner) -> list[str]:
    """
    Args:
        commands: commands to execute, each one even after another failed.
        run: executes a command and returns its stdout.

    Returns:
        The message of every command that failed.
    """
    errors: list[str] = []
    for argv in commands:
        try:
            run(argv)
        except RuntimeError as exc:
            errors.append(str(exc))
    return errors


def rekey(network: str, create: list[str], run: Runner) -> list[str]:
    """
    Args:
        network: the network's name.
        create: the command that creates it with its current labels.
        run: executes a command and returns its stdout.

    Returns:
        Ids of the containers moved from the old network to the new one. One
        with a fixed address joins first, before docker hands that address to
        another one.

    Raises:
        RuntimeError: a step failed; the old network and its containers were
            put back, and the message names each of them that was not.
    """
    listed = run(
        [
            "container",
            "ps",
            "--all",
            "--quiet",
            "--no-trunc",
            "--filter",
            f"network={network}",
        ]
    )
    members = listed.split()
    endpoints = {member: endpoint(network, member, run) for member in members}
    members.sort(key=lambda member: not endpoints[member]["IPAMConfig"])
    restore = restore_argv(network, run)
    old = subnets_of(restore)
    new = subnets_of(create) or old
    connects = [
        connect_argv(network, member, moved_settings(endpoints[member], old, new))
        for member in members
    ]
    returns = [connect_argv(network, member, endpoints[member]) for member in members]
    clear = [
        *(
            ["container", "network", "disconnect", "--force", network, member]
            for member in members
        ),
        ["container", "network", "rm", network],
    ]
    try:
        for argv in [*clear, create, *connects]:
            run(argv)
    except RuntimeError as exc:
        attempt(clear, run)
        lost = attempt([restore, *returns], run)
        raise RuntimeError(
            "; ".join([str(exc), *(f"not put back: {error}" for error in lost)])
        ) from exc
    return members


def _run(argv: list[str]) -> str:
    result = subprocess.run(argv, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"{' '.join(argv)}: {result.stderr.strip()}")
    return result.stdout


def main() -> int:
    ap = argparse.ArgumentParser(
        description=(
            "Create a network anew, because docker cannot change its labels or "
            "subnets, and move every attached container over without removing one."
        )
    )
    ap.add_argument("--network", required=True, help="Name of the network")
    ap.add_argument(
        "--subnet",
        action="append",
        help="Subnet it moves to with its labels and options, instead of a command",
    )
    ap.add_argument("create", nargs="*", help="Command that creates it, after --")
    args = ap.parse_args()
    if bool(args.subnet) == bool(args.create):
        ap.error("give either --subnet or the command that creates the network")

    create = args.create or resubnet_argv(args.network, args.subnet, _run)
    moved = rekey(args.network, create, _run)
    print(f"{args.network}: moved {len(moved)} container(s)")
    return 0


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    raise SystemExit(rc)
