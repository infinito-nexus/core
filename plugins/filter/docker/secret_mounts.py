from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

FILE_MOUNT_KIND = "secret"
_FRACTION = re.compile(r"(\.\d{6})\d+")


def secret_volumes(volumes: Any) -> dict[str, dict[str, Any]]:
    """
    Args:
        volumes: the role's ``volumes`` config, as ``lookup('config', ...)``
            renders it from ``meta/volumes.yml``.

    Returns:
        Volume name to ``{"source", "services", "targets"}``, keeping only the
        mounts whose ``when`` is not false.
    """
    found: dict[str, dict[str, Any]] = {}
    for name, entry in (volumes or {}).items():
        if not isinstance(entry, dict) or entry.get("type") != FILE_MOUNT_KIND:
            continue
        mounts = [
            mount
            for mount in entry.get("mounts") or []
            if str(mount.get("when", True)).strip().lower() not in ("false", "0", "")
        ]
        if mounts:
            found[str(name)] = {
                "source": entry.get("source"),
                "services": sorted({str(mount["service"]) for mount in mounts}),
                "targets": sorted({str(mount["target"]) for mount in mounts}),
            }
    return found


def secret_mount_services(volumes: dict[str, dict[str, Any]]) -> list[str]:
    """
    Args:
        volumes: the result of :func:`secret_volumes`.

    Returns:
        The compose services that mount any of ``volumes``.
    """
    return sorted(
        {service for entry in volumes.values() for service in entry["services"]}
    )


def _started(container: dict[str, Any]) -> float:
    raw = str(container["State"]["StartedAt"]).replace("Z", "+00:00")
    return datetime.fromisoformat(_FRACTION.sub(r"\1", raw)).astimezone(UTC).timestamp()


def stale_secret_mounts(
    containers: list[dict[str, Any]],
    volumes: dict[str, dict[str, Any]],
    stats: list[dict[str, Any]],
) -> list[str]:
    """
    Args:
        containers: ``container`` facts of ``docker_container_info`` results.
        volumes: the result of :func:`secret_volumes`.
        stats: results of an ``ansible.builtin.stat`` loop over
            ``volumes | dict2items``, each carrying ``item.key`` and ``stat``.

    Returns:
        One line per container that started before a secret file it mounts
        last changed, and per secret file no running container mounts.
    """
    changed = {
        str(result["item"]["key"]): float(result["stat"]["ctime"])
        for result in stats
        if result.get("stat", {}).get("exists")
    }
    problems: list[str] = []
    for name, entry in sorted(volumes.items()):
        if name not in changed:
            problems.append(f"secret file of '{name}' does not exist on the host")
            continue
        holders = [
            container
            for container in containers
            if container
            and {mount.get("Destination") for mount in container.get("Mounts") or []}
            & set(entry["targets"])
        ]
        if not holders:
            problems.append(f"no running container mounts the secret file of '{name}'")
        problems.extend(
            f"container {str(container['Name']).lstrip('/')} still runs the old secret file"
            for container in holders
            if _started(container) < changed[name]
        )
    return problems


class FilterModule:
    def filters(self):
        return {
            "secret_volumes": secret_volumes,
            "secret_mount_services": secret_mount_services,
            "stale_secret_mounts": stale_secret_mounts,
        }
