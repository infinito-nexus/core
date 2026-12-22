#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

SPEC_MODES = {
    "replicated": "Replicated",
    "global": "Global",
    "replicated-job": "ReplicatedJob",
    "global-job": "GlobalJob",
}

Runner = Callable[[list[str]], subprocess.CompletedProcess[str]]


def desired_modes(doc: Any) -> dict[str, str]:
    """
    Args:
        doc: the parsed compose file of the stack.

    Returns:
        Service key -> the ``Spec.Mode`` key docker gives the service the
        file deploys, ``Replicated`` where it names no ``deploy.mode``.
    """
    services = doc.get("services") if isinstance(doc, dict) else None
    modes: dict[str, str] = {}
    for name, spec in (services or {}).items():
        deploy = (spec or {}).get("deploy") or {}
        mode = "replicated" if "mode" not in deploy else str(deploy["mode"])
        if mode not in SPEC_MODES:
            raise ValueError(f"service '{name}' names unknown deploy mode '{mode}'")
        modes[str(name)] = SPEC_MODES[mode]
    return modes


def live_mode(service: str, run: Runner) -> str | None:
    """
    Args:
        service: the swarm service name.
        run: executes a command and returns its completed process.

    Returns:
        The ``Spec.Mode`` key of the running service, None when it does not exist.
    """
    result = run(
        ["docker", "service", "inspect", "--format", "{{json .Spec.Mode}}", service]
    )
    if result.returncode != 0:
        if "no such service" in result.stderr.lower():
            return None
        raise RuntimeError(f"docker service inspect {service}: {result.stderr.strip()}")
    return next(iter(json.loads(result.stdout)))


def changed_services(stack: str, modes: dict[str, str], run: Runner) -> list[str]:
    """
    Args:
        stack: the stack namespace.
        modes: :func:`desired_modes` of its compose file.
        run: executes a command and returns its completed process.

    Returns:
        Every running service of the stack whose mode differs from the one the
        file deploys; docker refuses to update a service across modes.
    """
    changed = []
    for name, mode in modes.items():
        service = f"{stack}_{name}"
        live = live_mode(service, run)
        if live is not None and live != mode:
            changed.append(service)
    return changed


def _run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, check=False)


def main() -> int:
    ap = argparse.ArgumentParser(
        description=(
            "Remove the services of a stack whose deploy mode the compose file "
            "changed, so the following docker stack deploy creates them anew."
        )
    )
    ap.add_argument("--chdir", required=True, help="Compose instance directory")
    ap.add_argument("--stack", required=True, help="Stack namespace")
    args = ap.parse_args()

    compose_file = Path(args.chdir) / "compose.yml"
    if not compose_file.is_file():
        raise RuntimeError(f"compose.yml not found at {compose_file}")
    with compose_file.open() as f:
        doc = yaml.safe_load(f)  # nocheck: direct-yaml
    for service in changed_services(args.stack, desired_modes(doc), _run):
        print(f">>> mode reset: removing {service}", file=sys.stderr)
        result = _run(["docker", "service", "rm", service])
        if result.returncode != 0:
            raise RuntimeError(f"docker service rm {service}: {result.stderr.strip()}")
    return 0


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    raise SystemExit(rc)
