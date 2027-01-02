#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import yaml

FOLDED_KEYS = {"environment", "volumes"}


def published_port(entry: Any) -> str:
    """
    Args:
        entry: one item of a service's ``ports``, in the short or long form.

    Returns:
        The host port it publishes, empty when docker picks one.
    """
    if isinstance(entry, dict):
        return str(entry["published"]) if "published" in entry else ""
    address, _, _ = str(entry).partition("/")
    return address.rpartition(":")[0].rpartition(":")[2]


def shares_a_port(service: dict[str, Any]) -> bool:
    """
    Args:
        service: one compose service.

    Returns:
        Whether two of its ports publish the same number, e.g. over udp and tcp.
    """
    published = [published_port(entry) for entry in service.get("ports") or []]
    return len(set(published)) < len(published)


def environment_of(service: dict[str, Any]) -> dict[str, Any]:
    """
    Args:
        service: one compose service, its environment a mapping or a list.

    Returns:
        The environment as a mapping; None marks a variable without a value.
    """
    environment = service.get("environment") or {}
    if isinstance(environment, dict):
        return dict(environment)
    pairs = (str(item).partition("=") for item in environment)
    return {name: value if equals else None for name, equals, value in pairs}


def fold(compose: dict[str, Any], override: dict[str, Any]) -> list[str]:
    """Move the additions to a service with a shared port into its own file.

    Args:
        compose: the parsed compose file, changed in place.
        override: the parsed override on top of it, changed in place.

    Returns:
        The folded services. ``docker stack deploy`` merges the ports of a
        service two files name by their number alone and drops all but one.
    """
    services = compose["services"]
    additions = override["services"]
    folded = [
        name for name in additions if name in services and shares_a_port(services[name])
    ]
    for name in folded:
        service, added = services[name], additions.pop(name)
        unknown = sorted(set(added) - FOLDED_KEYS)
        if unknown:
            raise ValueError(f"service '{name}' overrides {', '.join(unknown)} too")
        service["environment"] = environment_of(service) | environment_of(added)
        volumes = service.get("volumes") or []
        service["volumes"] = volumes + [
            volume for volume in added.get("volumes") or [] if volume not in volumes
        ]
    return folded


def _load(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)  # nocheck: direct-yaml


def _save(path: Path, doc: dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        yaml.safe_dump(  # nocheck: direct-yaml
            doc, handle, sort_keys=False, default_flow_style=False
        )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=(
            "Fold the CA trust override of every service that publishes one "
            "port number twice into compose.yml, so docker stack deploy keeps both."
        )
    )
    ap.add_argument("--compose", required=True, type=Path, help="Compose file")
    ap.add_argument("--override", required=True, type=Path, help="CA trust override")
    args = ap.parse_args(argv)

    compose, override = _load(args.compose), _load(args.override)
    folded = fold(compose, override)
    if folded:
        _save(args.compose, compose)
        _save(args.override, override)
        print(f">>> port fold: {', '.join(folded)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
