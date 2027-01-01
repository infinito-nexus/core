from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.kubernetes.status import HEALTHY
from utils.sizes import docker_to_bytes

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


def version_gaps(
    items: Sequence[Mapping[str, Any]], versions: Sequence[str]
) -> list[str]:
    """
    Args:
        items: the servers and the storage classes, as the cluster lists them.
        versions: the release lines of Kubernetes the operator supports.

    Returns:
        A line for each version of a server that is in none of them.
    """
    running = {
        item["status"]["nodeInfo"]["kubeletVersion"]
        for item in items
        if item["kind"] == "Node"
    }
    return [
        f"a server runs Kubernetes {found}, and the operator supports "
        f"{', '.join(versions)}"
        for found in sorted(running)
        if ".".join(found.lstrip("v").split(".")[:2]) not in versions
    ]


def memory_gaps(settings: Mapping[str, Any]) -> list[str]:
    """
    Args:
        settings: the settings of the engine with ``mem_reservation``,
            ``mem_limit`` and the server settings as ``parameters``.

    Returns:
        A line when the memory that PostgreSQL shares, which follows the
        limit, is more than what the server keeps free for an instance. The
        operator refuses such a cluster.
    """
    shared = settings["parameters"]["shared_buffers"]
    reserved = settings["mem_reservation"]
    line = (
        f"services.postgres.mem_limit {settings['mem_limit']} makes PostgreSQL share "
        f"{shared} of memory, more than services.postgres.mem_reservation {reserved}: "
        "raise the reservation, too"
    )
    return [line] if docker_to_bytes(shared) > docker_to_bytes(reserved) else []


def image_steps(
    clusters: Sequence[Mapping[str, Any]], name: str, image: str
) -> list[str]:
    """
    Args:
        clusters: the clusters that exist already, as the cluster lists them.
        name: the name of the cluster in the settings of the role.
        image: the image the engine gets.

    Returns:
        The images to deploy one after the other. The operator refuses a new
        image together with new settings, so a healthy cluster takes the settings
        with the image it runs. One that is not healthy goes straight to the new
        image, because the one it has may never start.
    """
    running = [
        item["spec"]["imageName"]
        for item in clusters
        if item["metadata"]["name"] == name
        and (item.get("status") or {}).get("phase") == HEALTHY
    ]
    return list(dict.fromkeys([*running, image]))
