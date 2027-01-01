#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Callable
from typing import Any

Runner = Callable[[list[str]], str]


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


def restore_argv(network: str, run: Runner) -> list[str]:
    """
    Args:
        network: the network's name.
        run: executes a command and returns its stdout.

    Returns:
        The command that creates the network with the families, subnets,
        labels and options it carries now.
    """
    state = json.loads(
        run(
            ["container", "network", "inspect", "--format", "{{json .}}", network],
        )
    )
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
        Ids of the containers moved from the old network to the new one.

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
    connects = [
        connect_argv(network, member, endpoint(network, member, run))
        for member in members
    ]
    restore = restore_argv(network, run)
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
        lost = attempt([restore, *connects], run)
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
            "Create a network anew, because docker cannot change its labels, "
            "and move every attached container over without removing one."
        )
    )
    ap.add_argument("--network", required=True, help="Name of the network")
    ap.add_argument("create", nargs="+", help="Command that creates it, after --")
    args = ap.parse_args()

    moved = rekey(args.network, args.create, _run)
    print(f"{args.network}: moved {len(moved)} container(s)")
    return 0


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    raise SystemExit(rc)
