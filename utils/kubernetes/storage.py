from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import REPLICATED, Volume
from utils.kubernetes.steps import step_command
from utils.sizes import to_bytes

if TYPE_CHECKING:
    from collections.abc import Collection, Container, Iterable, Iterator, Mapping

SEED = ".seed"
COPY = "copy"


def fill_volumes(
    container: Mapping[str, Any],
    volumes: Iterable[Mapping[str, Any]],
    filled: Iterable[str] = (),
    empty: Iterable[str] = (),
    shared: Container[str] = (),
) -> list[dict[str, Any]]:
    """
    Args:
        container: the container of the pod, with its mounts and its rights.
        volumes: the volumes of the pod.
        filled: the mount paths of the folders that start with the files of
            the image, as ``Rights.filled`` names them.
        empty: the mount paths of the volumes that get no file of the image,
            as ``Rights.empty`` names them.
        shared: the volumes that pods of other services mount too.

    Returns:
        The step that gives an empty volume and each filled folder the files
        the image holds at its mount path, as Docker does; no step for a pod
        that has neither. A filled folder lies in ``COPY`` of its volume, which
        the step makes with the mode of the folder in the image.
        It finishes a copy that broke off, unless another user left the mark,
        and then makes the folders ``_folders`` names. At a shared volume it
        waits for the step of the other pod, with ``flock`` of the image, and
        says so when the image has none; every pod takes the locks in the order
        of the names.
        A volume with a seed folder beside it, mounted at its path plus
        ``SEED``, gets a step of its own that runs the ``seed.py`` of that
        folder. A step runs as the user of the container and gets no capability.
    """
    claims = {item["name"] for item in volumes if "persistentVolumeClaim" in item}
    mounted = {mount["mountPath"]: mount for mount in container.get("volumeMounts", ())}
    wanted, left_out = set(filled), {path.rstrip("/") for path in empty}
    targets: dict[str, str] = {}
    mounts, steps = [], []
    locks: dict[str, str] = {}
    for path, mount in mounted.items():
        if path in wanted or (
            mount["name"] in claims
            and not mount["readOnly"]
            and path.rstrip("/") not in left_out
        ):
            target = f"/.infinito-volumes/{len(mounts)}"
            targets[path] = f"{target}/{COPY}" if path in wanted else target
            if mount["name"] in shared:
                locks[mount["name"]] = target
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
        command = _fill_command(mounted, targets)
        if locks:
            names = sorted(locks)
            lock = [part for name in names for part in ("flock", locks[name])]
            told = (str(container["image"]), ", ".join(names))
            command = step_command("take_locks.sh", *told, *lock, *command)
        steps.insert(0, _step(container, "fill-volumes", command, mounts))
    return steps


def _fill_command(mounted: Iterable[str], targets: Mapping[str, str]) -> list[str]:
    """
    Args:
        mounted: the mount paths of the container.
        targets: where the step sees each volume it fills, by mount path.

    Returns:
        The command that fills them and then makes the folders inside them.
    """
    pairs = [part for pair in targets.items() for part in pair]
    folders = _folders(mounted, targets)
    return step_command(
        "fill_volumes.sh", *pairs, *(["--", *folders] if folders else [])
    )


def _folders(mounted: Iterable[str], targets: Mapping[str, str]) -> list[str]:
    """
    Args:
        mounted: the mount paths of the container.
        targets: where the step sees each volume it fills, by mount path.

    Returns:
        The folders inside those volumes that another mount lies in. The
        runtime would make a missing one as root, closed to the app.
    """
    known = {PurePosixPath(path): targets.get(path) for path in mounted}
    found = set()
    for path in known:
        around = next((folder for folder in path.parents if folder in known), None)
        if around and known[around] and path.parent != around:
            found.add(f"{known[around]}/{path.parent.relative_to(around)}")
    return sorted(found)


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


def volume_groups(
    services: Mapping[str, Mapping[str, Any]], volumes: Collection[str]
) -> tuple[dict[str, str], frozenset[str]]:
    """
    Args:
        services: the services of the merged Compose document.
        volumes: the named volumes that only one server mounts at a time.

    Returns:
        The first service of the group for each service that is tied to another
        one by such a volume, directly or through a third one, and the volumes
        that several services mount.
    """
    users: dict[str, list[str]] = {}
    for name, service in services.items():
        for volume in set(_mounted(service)) & set(volumes):
            users.setdefault(volume, []).append(name)
    shared = {volume: names for volume, names in users.items() if len(names) > 1}
    first = {name: name for names in shared.values() for name in names}
    rank = {name: index for index, name in enumerate(services)}
    for names in shared.values():
        tied = {first[name] for name in names}
        head = min(tied, key=rank.__getitem__)
        first.update({name: head for name, old in first.items() if old in tied})
    return first, frozenset(shared)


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
