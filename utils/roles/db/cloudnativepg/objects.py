from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.kubernetes.model import MANAGED_LABEL, MANAGER, ROLE_LABEL
from utils.sizes import docker_to_bytes

if TYPE_CHECKING:
    from collections.abc import Mapping

API = "postgresql.cnpg.io/v1"


def labels_of(role: str) -> dict[str, str]:
    return {ROLE_LABEL: role, MANAGED_LABEL: MANAGER}


def named(role: str, api: str, kind: str, name: str, **fields: Any) -> dict[str, Any]:
    return {
        "apiVersion": api,
        "kind": kind,
        "metadata": {"name": name, "namespace": role, "labels": labels_of(role)},
        **fields,
    }


def tcp(*ports: int) -> list[dict[str, Any]]:
    return [{"port": port, "protocol": "TCP"} for port in ports]


def resources(sizes: Mapping[str, Any]) -> dict[str, Any]:
    millis = round(float(sizes["cpus"]) * 1000)
    return {
        "limits": {
            "cpu": f"{millis}m",
            "memory": str(docker_to_bytes(sizes["mem_limit"])),
        },
        "requests": {
            "cpu": f"{max(1, millis // 4)}m",
            "memory": str(docker_to_bytes(sizes["mem_reservation"])),
        },
    }
