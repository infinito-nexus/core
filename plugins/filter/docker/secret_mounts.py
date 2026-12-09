from __future__ import annotations

import posixpath
import re
from datetime import UTC, datetime
from typing import Any

from utils.networks.ownership import PROJECT_LABEL

FILE_MOUNT_KIND = "secret"
SERVICE_LABEL = "com.docker.compose.service"
_FRACTION = re.compile(r"(\.\d{6})\d+")


def secret_volumes(volumes: Any) -> dict[str, dict[str, Any]]:
    """
    Args:
        volumes: the role's ``volumes`` config, as ``lookup('config', ...)``
            renders it from ``meta/volumes.yml``.

    Returns:
        Volume name to ``{"source", "services", "mounts"}``, keeping only the
        mounts whose ``when`` is not false; ``mounts`` lists each
        ``[service, target]`` pair.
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
                "mounts": sorted(
                    {(str(mount["service"]), str(mount["target"])) for mount in mounts}
                ),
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


def _holds(
    container: dict[str, Any], project: str, service: str, source: str, target: str
) -> bool:
    if not container:
        return False
    labels = (container.get("Config") or {}).get("Labels") or {}
    if labels.get(PROJECT_LABEL) != project or labels.get(SERVICE_LABEL) != service:
        return False
    return any(
        mount.get("Destination") == target
        and posixpath.normpath(str(mount.get("Source"))) == posixpath.normpath(source)
        for mount in container.get("Mounts") or []
    )


def stale_secret_mounts(
    containers: list[dict[str, Any]],
    volumes: dict[str, dict[str, Any]],
    stats: list[dict[str, Any]],
    project: str,
) -> list[str]:
    """
    Args:
        containers: ``container`` facts of ``docker_container_info`` results.
        volumes: the result of :func:`secret_volumes`.
        stats: results of an ``ansible.builtin.stat`` loop over
            ``volumes | dict2items``, each carrying ``item.key`` and ``stat``.
        project: the compose project of the role's instance; containers of
            other projects never count as holders.

    Returns:
        One line per container that started before a secret file it mounts
        last changed, and per declared ``[service, target]`` mount no running
        container of that project and service holds with the declared source.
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
        for service, target in entry["mounts"]:
            holders = [
                container
                for container in containers
                if _holds(container, project, service, str(entry["source"]), target)
            ]
            if not holders:
                problems.append(
                    f"no running container of service '{service}' mounts the "
                    f"secret file of '{name}' at {target}"
                )
            problems.extend(
                f"container {str(container['Name']).lstrip('/')} still runs the old secret file"
                for container in holders
                if _started(container) < changed[name]
            )
    return list(dict.fromkeys(problems))


class FilterModule:
    def filters(self):
        return {
            "secret_volumes": secret_volumes,
            "secret_mount_services": secret_mount_services,
            "stale_secret_mounts": stale_secret_mounts,
        }
