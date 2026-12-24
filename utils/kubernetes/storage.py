from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import REPLICATED, Volume
from utils.sizes import to_bytes

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping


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
