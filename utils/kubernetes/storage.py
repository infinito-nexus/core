from __future__ import annotations

from itertools import dropwhile
from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import REPLICATED, Volume
from utils.sizes import to_bytes

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

SEED = ".seed"
FILL = PROJECT_ROOT / "roles/sys-svc-compose/files/shell/kubernetes/fill_volumes.sh"


def fill_program() -> str:
    """
    Returns:
        What the step runs: the file from its first line that is no comment.
    """
    lines = read_text(str(FILL)).splitlines(keepends=True)
    return "".join(dropwhile(lambda line: line.startswith("#"), lines))


def fill_volumes(
    container: Mapping[str, Any],
    volumes: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """
    Args:
        container: the container of the pod, with its mounts and its rights.
        volumes: the volumes of the pod.

    Returns:
        The step that gives an empty volume the files the image holds at its
        mount path, as Docker does; no step for a pod that writes to no volume.
        It finishes a copy that broke off, unless another user left the mark.
        A volume with a seed folder beside it, mounted at its path plus
        ``SEED``, gets a step of its own that runs the ``seed.py`` of that
        folder. A step runs as the user of the container and gets no capability.
    """
    claims = {item["name"] for item in volumes if "persistentVolumeClaim" in item}
    mounted = {mount["mountPath"]: mount for mount in container.get("volumeMounts", ())}
    paths, mounts, steps = [], [], []
    for path, mount in mounted.items():
        if mount["name"] in claims and not mount["readOnly"]:
            target = f"/.infinito-volumes/{len(mounts)}"
            paths += [path, target]
            mounts.append({"name": mount["name"], "mountPath": target})
        if mount["name"] in claims and path + SEED in mounted:
            steps.append(
                _step(
                    container,
                    f"seed-{len(steps)}",
                    ["python3", f"{path}{SEED}/seed.py", path],
                    [
                        {"name": mount["name"], "mountPath": path},
                        mounted[path + SEED],
                    ],
                )
            )
    if mounts:
        script = ["sh", "-c", fill_program().replace("$(", "$$("), "sh", *paths]
        steps.insert(0, _step(container, "fill-volumes", script, mounts))
    return steps


def _step(
    container: Mapping[str, Any],
    name: str,
    command: list[str],
    mounts: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "name": name,
        "image": container["image"],
        "command": command,
        "resources": container["resources"],
        "terminationMessagePolicy": "FallbackToLogsOnError",
        "securityContext": {
            **container["securityContext"],
            "capabilities": {"drop": ["ALL"]},
        },
        "volumeMounts": mounts,
    }


def _mounted(service: Mapping[str, Any]) -> Iterator[str]:
    for item in service.get("volumes") or []:
        yield str(
            item.get("source") if hasattr(item, "get") else str(item).partition(":")[0]
        )


def _declared(services: Mapping[str, Any], name: str) -> Any:
    return (services.get(name) or {}).get("min_storage")


def declared_volumes(
    role: str,
    model: Mapping[str, Any],
    services: Mapping[str, Any],
    primary: str,
    classes: Mapping[str, str],
) -> dict[str, Volume]:
    """
    Args:
        role: the role id, for an error.
        model: the merged Compose document of the role.
        services: the services of the role's configuration, with their
            ``min_storage``.
        primary: the service whose ``min_storage`` counts for a container the
            role declares none for.
        classes: the StorageClass the inventory maps each kind to.

    Returns:
        Every named volume that a service mounts. It is as large as the largest
        ``min_storage`` among those services.

    Raises:
        RenderError: neither the service nor the primary one declares a size.
    """
    sizes: dict[str, int] = {}
    for name, service in (model.get("services") or {}).items():
        for volume in _mounted(service):
            if volume not in (model.get("volumes") or {}):
                continue
            size = _declared(services, name) or _declared(services, primary)
            if not size:
                raise RenderError(
                    f"{role}: service {name!r}: key 'min_storage': volume "
                    f"{volume!r} needs it for its size, and the role declares none"
                )
            sizes[volume] = max(sizes.get(volume, 0), to_bytes(size))
    return {
        volume: Volume(classes[REPLICATED], REPLICATED, str(size))
        for volume, size in sizes.items()
    }
