#!/usr/bin/env python3
from __future__ import annotations

import argparse
import http.client
import json
import os
import socket
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

Call = Callable[[str, str, Any], Any]

SOCKET = "/var/run/docker.sock"
CALL_SECONDS = 120
POLL_SECONDS = 5
STACK_LABEL = "com.docker.stack.namespace"
CONFIG_HASH_LABEL = "com.docker.compose.config-hash"
VXLAN_OPTION = "com.docker.network.driver.overlay.vxlanid_list"
JOB_MODES = ("ReplicatedJob", "GlobalJob")


class _Connection(http.client.HTTPConnection):
    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(SOCKET)


def engine(method: str, path: str, body: Any) -> Any:
    """
    Args:
        method: the HTTP verb.
        path: the API path with its query.
        body: the JSON body, None for none.

    Returns:
        The decoded answer of the docker engine.

    Raises:
        RuntimeError: the engine refused the call.
    """
    connection = _Connection("localhost", timeout=CALL_SECONDS)
    try:
        connection.request(
            method,
            path,
            body=None if body is None else json.dumps(body),
            headers={"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        answer = json.loads(response.read())
    finally:
        connection.close()
    if response.status >= http.client.BAD_REQUEST:
        raise RuntimeError(f"{method} {path}: {answer.get('message')}")
    return answer


def network_body(network: Mapping[str, Any], subnets: list[str]) -> dict[str, Any]:
    """
    Args:
        network: the ``docker network inspect`` object of an overlay.
        subnets: the subnets it moves to.

    Returns:
        The request that creates it on ``subnets`` with its labels and options.
    """
    return {
        "Name": network["Name"],
        "Driver": network["Driver"],
        "Scope": network["Scope"],
        "Attachable": network["Attachable"],
        "IPAM": {
            "Driver": "default",
            "Config": [{"Subnet": subnet} for subnet in subnets],
        },
        "Labels": {
            key: value
            for key, value in (network["Labels"] or {}).items()
            if key != CONFIG_HASH_LABEL
        },
        "Options": {
            key: value
            for key, value in (network["Options"] or {}).items()
            if key != VXLAN_OPTION
        },
    }


def named_spec(spec: Mapping[str, Any], names: Mapping[str, str]) -> dict[str, Any]:
    """
    Args:
        spec: the ``Spec`` of a service.
        names: network id -> network name.

    Returns:
        The spec with every network named, because a network created anew gets
        another id.
    """
    task = spec["TaskTemplate"]
    networks = [
        {**entry, "Target": names.get(entry["Target"], entry["Target"])}
        for entry in task.get("Networks") or []
    ]
    return {**spec, "TaskTemplate": {**task, "Networks": networks}}


def _stack(spec: Mapping[str, Any]) -> str:
    return (spec.get("Labels") or {}).get(STACK_LABEL, "")


def _load(state_file: Path) -> dict[str, Any]:
    if state_file.is_file():
        return json.loads(state_file.read_text())
    return {"networks": {}, "services": {}}


def save(
    state_file: Path, moves: Mapping[str, list[str]], wanted: list[str], call: Call
) -> int:
    """Write down the networks and services a migration is about to remove.

    Args:
        state_file: where they are kept until :func:`restore`. What an
            interrupted migration left in it stays, except for the networks
            and stacks that exist again.
        moves: name of an overlay -> the subnets it moves to.
        wanted: names of the services to keep.
        call: :func:`engine`.

    Returns:
        How many services the file holds.
    """
    networks = call("GET", "/networks", None)
    services = call("GET", "/services?status=true", None)
    names = {network["Id"]: network["Name"] for network in networks}
    stacks = {_stack(service["Spec"]) for service in services}
    left = _load(state_file)
    state = {
        "networks": {
            name: body
            for name, body in left["networks"].items()
            if name not in names.values()
        },
        "services": {
            name: entry
            for name, entry in left["services"].items()
            if _stack(entry["spec"]) not in stacks
        },
    }
    for name, subnets in moves.items():
        state["networks"][name] = network_body(
            call("GET", f"/networks/{name}?scope=swarm", None), subnets
        )
    for service in sorted(services, key=lambda entry: entry["CreatedAt"]):
        spec = service["Spec"]
        if spec["Name"] in wanted and not any(
            mode in spec["Mode"] for mode in JOB_MODES
        ):
            state["services"][spec["Name"]] = {
                "spec": named_spec(spec, names),
                "running": service["ServiceStatus"]["RunningTasks"],
            }
    if state["networks"] or state["services"]:
        state_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        draft = state_file.with_suffix(".tmp")
        draft.unlink(missing_ok=True)
        with os.fdopen(
            os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
        ) as handle:
            json.dump(state, handle)
        draft.replace(state_file)
    else:
        state_file.unlink(missing_ok=True)
    return len(state["services"])


def _waiting(services: Mapping[str, Any], call: Call) -> list[str]:
    running = {
        service["Spec"]["Name"]: service["ServiceStatus"]["RunningTasks"]
        for service in call("GET", "/services?status=true", None)
    }
    return [
        name
        for name, entry in services.items()
        if running.get(name, 0) < entry["running"]
    ]


def restore(state_file: Path, seconds: int, call: Call) -> int:
    """Create the saved networks and services again, as they were.

    Args:
        state_file: what :func:`save` wrote; without it nothing happens. It is
            removed once everything in it exists.
        seconds: how long the services may take to run as many tasks as before.
        call: :func:`engine`.

    Returns:
        How many services came back.

    Raises:
        RuntimeError: docker refused a network or a service, or a service did
            not run again in time.
    """
    state = _load(state_file)
    networks = {network["Name"] for network in call("GET", "/networks", None)}
    services = {entry["Spec"]["Name"] for entry in call("GET", "/services", None)}
    requests = [
        *(
            ("/networks/create", body)
            for name, body in state["networks"].items()
            if name not in networks
        ),
        *(
            ("/services/create", entry["spec"])
            for name, entry in state["services"].items()
            if name not in services
        ),
    ]
    errors = []
    for path, body in requests:
        try:
            call("POST", path, body)
        except RuntimeError as exc:
            errors.append(f"{body['Name']}: {exc}")
    if errors:
        raise RuntimeError("; ".join(errors))
    state_file.unlink(missing_ok=True)

    deadline = time.monotonic() + seconds
    while waiting := _waiting(state["services"], call):
        if time.monotonic() >= deadline:
            raise RuntimeError(f"not running after {seconds} s: {', '.join(waiting)}")
        time.sleep(POLL_SECONDS)
    return len(state["services"])


def main() -> int:
    ap = argparse.ArgumentParser(
        description=(
            "Keep the swarm services a network migration removes, and create "
            "them again on the moved networks."
        )
    )
    ap.add_argument("--state", required=True, type=Path, help="File that keeps them")
    actions = ap.add_subparsers(dest="action", required=True)
    saving = actions.add_parser("save")
    saving.add_argument(
        "--moves", required=True, type=json.loads, help='{"<network>": ["<subnet>"]}'
    )
    saving.add_argument("services", nargs="*", help="Services the migration removes")
    restoring = actions.add_parser("restore")
    restoring.add_argument("--wait", required=True, type=int, help="Seconds to wait")
    args = ap.parse_args()

    if args.action == "save":
        count = save(args.state, args.moves, args.services, engine)
    else:
        count = restore(args.state, args.wait, engine)
    print(f"{args.action}: {count} service(s)")
    return 0


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    raise SystemExit(rc)
