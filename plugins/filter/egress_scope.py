from __future__ import annotations

from typing import Any

from utils.networks.egress_scope import scope_networks
from utils.networks.egress_scope_views import (
    compose_findings,
    inspect_breaching,
    inspect_findings,
    joined_networks,
    mounted_volumes,
)


def _names(values: Any) -> list[str]:
    return [str(value) for value in values or []]


def _own(own: Any) -> dict[str, dict[str, Any]]:
    return {
        str(name): {
            "bridge": str((want or {}).get("bridge") or ""),
            "subnet": str((want or {}).get("subnet") or ""),
            "writable": _names((want or {}).get("writable")),
            "readable": _names((want or {}).get("readable")),
        }
        for name, want in dict(own or {}).items()
    }


def egress_scope_networks(
    roles: Any, bridges: Any, subnets: Any, compositions: Any, files: Any
) -> dict:
    """Args:
    roles: the scoped role ids.
    bridges: role id to the kernel name of its scope bridge.
    subnets: role id to its ``networks.local.subnet``.
    compositions: ``DIR_COMPOSITIONS``.
    files: the trusted CA files every scoped container may bind.
    """
    return scope_networks(
        _names(roles),
        dict(bridges or {}),
        dict(subnets or {}),
        str(compositions),
        _names(files),
    )


def egress_scope_compose_findings(config: Any, own: Any, dns: Any) -> list[str]:
    """Args:
    config: the parsed ``compose config --format json`` output.
    own: the ``egress_scope_networks`` mapping.
    dns: the scope's resolvers.
    """
    return compose_findings(config, _own(own), _names(dns))


def egress_scope_joined_networks(containers: Any) -> list[str]:
    """Args:
    containers: the parsed ``docker inspect --type container`` output.
    """
    return joined_networks(containers)


def egress_scope_mounted_volumes(containers: Any) -> list[str]:
    """Args:
    containers: the parsed ``docker inspect --type container`` output.
    """
    return mounted_volumes(containers)


def egress_scope_inspect_findings(
    containers: Any, own: Any, networks: Any, volumes: Any, dns: Any
) -> list[str]:
    """Args:
    containers: the parsed ``docker inspect --type container`` output.
    own: the ``egress_scope_networks`` mapping.
    networks: the parsed ``docker network inspect`` of the joined networks.
    volumes: the parsed ``docker volume inspect`` of the mounted volumes.
    dns: the scope's resolvers.
    """
    return inspect_findings(containers, _own(own), networks, volumes, _names(dns))


def egress_scope_inspect_breaching(
    containers: Any, own: Any, networks: Any, volumes: Any, dns: Any
) -> list[str]:
    """Args:
    containers: the parsed ``docker inspect --type container`` output.
    own: the ``egress_scope_networks`` mapping.
    networks: the parsed ``docker network inspect`` of the joined networks.
    volumes: the parsed ``docker volume inspect`` of the mounted volumes.
    dns: the scope's resolvers.
    """
    return inspect_breaching(containers, _own(own), networks, volumes, _names(dns))


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "egress_scope_networks": egress_scope_networks,
            "egress_scope_compose_findings": egress_scope_compose_findings,
            "egress_scope_joined_networks": egress_scope_joined_networks,
            "egress_scope_mounted_volumes": egress_scope_mounted_volumes,
            "egress_scope_inspect_findings": egress_scope_inspect_findings,
            "egress_scope_inspect_breaching": egress_scope_inspect_breaching,
        }
