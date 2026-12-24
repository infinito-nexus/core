from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import REPLICATED, Volume
from utils.sizes import to_bytes

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

FILL = """\
set -eu
while [ "$#" -gt 0 ]; do
	mark="$2/.infinito-filling"
	held=$(ls -A "$2")
	if [ -z "$held" ] || [ "$held" = lost+found ]; then
		: >"$mark"
		[ -O "$mark" ] || {
			rm "$mark"
			echo "the volume at $1 does not keep the owner of a file" >&2
			exit 1
		}
	elif [ ! -f "$mark" ] || [ -L "$mark" ] || [ ! -O "$mark" ]; then
		shift 2
		continue
	fi
	if [ -d "$1" ] && [ "$(id -u)" = 0 ]; then
		cp -a "$1/." "$2/"
	elif [ -d "$1" ]; then
		cp -Rf "$1/." "$2/"
	fi
	sync -f "$2" 2>/dev/null || sync
	rm "$mark"
	shift 2
done
"""
_ROOT_TO_COPY = {
    "runAsUser": 0,
    "capabilities": {
        "drop": ["ALL"],
        "add": ["CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID"],
    },
}


def fill_volumes(
    container: Mapping[str, Any],
    volumes: Iterable[Mapping[str, Any]],
    account: Mapping[str, int],
) -> list[dict[str, Any]]:
    """
    Args:
        container: the container of the pod, with its mounts.
        volumes: the volumes of the pod.
        account: the user and group the role names for the container, empty when
            it names none.

    Returns:
        The step that gives an empty volume the files the image holds at its
        mount path, as Docker does; no step for a pod that writes to no volume.
        It finishes a copy that broke off, unless another user left the mark.
        It runs as the user the role names. Where that is root or nobody, it runs
        as root with nothing but the rights to copy files with their owners.
    """
    claims = {item["name"] for item in volumes if "persistentVolumeClaim" in item}
    paths, mounts = [], []
    for mount in container.get("volumeMounts", ()):
        if mount["name"] in claims and not mount["readOnly"]:
            target = f"/.infinito-volumes/{len(mounts)}"
            paths += [mount["mountPath"], target]
            mounts.append({"name": mount["name"], "mountPath": target})
    if not mounts:
        return []
    return [
        {
            "name": "fill-volumes",
            "image": container["image"],
            "command": ["sh", "-c", FILL.replace("$(", "$$("), "sh", *paths],
            "resources": container["resources"],
            "terminationMessagePolicy": "FallbackToLogsOnError",
            "securityContext": {
                "allowPrivilegeEscalation": False,
                "readOnlyRootFilesystem": True,
                **(account if account.get("runAsUser") else _ROOT_TO_COPY),
            },
            "volumeMounts": mounts,
        }
    ]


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
