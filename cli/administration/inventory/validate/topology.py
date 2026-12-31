"""Cluster topology validation: one mode per inventory, quorum sizes and group membership."""

from __future__ import annotations

from pathlib import Path

from utils.modes import KUBERNETES
from utils.roles.db.instances import (
    SWARM_NODE_GROUP,
    coordination_store,
    ha_engines,
    is_valid_quorum_size,
)
from utils.roles.deploy import role_has_stack
from utils.roles.meta_lookup import (
    get_role_declared_modes,
    get_role_mode_enabled,
    get_role_needs_own_cluster,
)

from .loaders import load_yaml_file

MANAGER_GROUP = "svc-swarm-manager"
K3S_MEMBER_GROUP = "svc-k3s-member"
K3S_SERVER_GROUP = "svc-k3s-server"
K8S_API_GROUP = "svc-k8s-api"
MESH_GROUP = "svc-net-wireguard"


def _collect_groups(inv_dir) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for f in sorted(Path(inv_dir).glob("*.yml")):
        data = load_yaml_file(f)
        if not isinstance(data, dict):
            continue
        children = (data.get("all") or {}).get("children")
        if not isinstance(children, dict):
            continue
        for grp, node in children.items():
            hosts = (node or {}).get("hosts") if isinstance(node, dict) else None
            members = groups.setdefault(grp, [])
            for host in hosts or {}:
                if host not in members:
                    members.append(host)
    return groups


def validate_kubernetes_topology(inv_dir) -> list[str]:
    """Return topology errors of the Kubernetes groups in ``inv_dir``.

    Args:
        inv_dir: inventory directory whose ``*.yml`` files are merged.
    """
    groups = _collect_groups(inv_dir)
    nodes = groups.get(K3S_MEMBER_GROUP, [])
    servers = groups.get(K3S_SERVER_GROUP, [])
    api = groups.get(K8S_API_GROUP, [])
    if not (nodes or servers or api):
        return []
    errs = [
        f"Group '{swarm_group}' has hosts next to Kubernetes groups; "
        "one inventory runs exactly one deployment mode"
        for swarm_group in (SWARM_NODE_GROUP, MANAGER_GROUP)
        if groups.get(swarm_group)
    ]
    if api and (nodes or servers):
        errs.append(
            f"Group '{K8S_API_GROUP}' names an existing cluster, but "
            f"'{K3S_MEMBER_GROUP}' or '{K3S_SERVER_GROUP}' asks for one to be set up"
        )
    if len(api) > 1:
        errs.append(f"Group '{K8S_API_GROUP}' has {len(api)} hosts; it must hold 1")
    if nodes and not servers:
        errs.append(
            f"Group '{K3S_MEMBER_GROUP}' has hosts but '{K3S_SERVER_GROUP}' is empty"
        )
    elif not is_valid_quorum_size(len(servers)):
        errs.append(
            f"Group '{K3S_SERVER_GROUP}' has {len(servers)} hosts; "
            "it must hold 1 host or an odd number of at least 3"
        )
    errs.extend(
        f"Group '{K3S_SERVER_GROUP}' lists host '{host}', which is not in '{K3S_MEMBER_GROUP}'"
        for host in servers
        if host not in nodes
    )
    errs.extend(
        f"Host '{host}' is in '{K3S_MEMBER_GROUP}' and in '{MESH_GROUP}'; "
        "both need the UDP ports 51820 and 51821"
        for host in groups.get(MESH_GROUP, [])
        if host in nodes
    )
    return errs


def validate_kubernetes_roles(inv_dir, roles_dir) -> list[str]:
    """Return an error per deployed role that does not run on Kubernetes.

    Args:
        inv_dir: inventory directory whose ``*.yml`` files are merged.
        roles_dir: the repository's roles directory.

    Returns:
        One error per role with a stack that is not enabled for the mode, per
        host role that switches the mode off by name, and per role that needs
        the own cluster when the inventory names the one of a customer.
    """
    groups = _collect_groups(inv_dir)
    if not (groups.get(K3S_MEMBER_GROUP) or groups.get(K8S_API_GROUP)):
        return []
    refused = [
        f"Group '{group}' has hosts, but this role runs on the cluster of "
        f"'{K3S_MEMBER_GROUP}' only, not on the customer's cluster of "
        f"'{K8S_API_GROUP}'; take it out of the inventory"
        for group, hosts in sorted(groups.items())
        if hosts
        and groups.get(K8S_API_GROUP)
        and get_role_needs_own_cluster(Path(roles_dir) / group)
    ]
    return refused + [
        f"Group '{group}' has hosts, but this role does not run on Kubernetes yet; "
        "take it out of the inventory"
        for group, hosts in sorted(groups.items())
        if hosts
        and (
            role_has_stack(Path(roles_dir) / group)
            or KUBERNETES in get_role_declared_modes(Path(roles_dir) / group)
        )
        and not get_role_mode_enabled(Path(roles_dir) / group, mode=KUBERNETES)
    ]


def validate_swarm_topology(inv_dir) -> list[str]:
    """Return topology errors for the inventory in ``inv_dir``.

    Args:
        inv_dir: inventory directory whose ``*.yml`` files are merged.
    """
    groups = _collect_groups(inv_dir)
    errs: list[str] = []
    managers = groups.get(MANAGER_GROUP, [])
    nodes = set(groups.get(SWARM_NODE_GROUP, []))
    if len(nodes) > 1 and not managers:
        errs.append(
            f"Group '{SWARM_NODE_GROUP}' has hosts but '{MANAGER_GROUP}' is empty"
        )
    elif not is_valid_quorum_size(len(managers)):
        errs.append(
            f"Group '{MANAGER_GROUP}' has {len(managers)} hosts; "
            "it must hold 1 host or an odd number of at least 3"
        )
    store = coordination_store()
    store_members = groups.get(store, [])
    if not is_valid_quorum_size(len(store_members)):
        errs.append(
            f"Group '{store}' has {len(store_members)} hosts; "
            "it must hold 1 member or an odd number of at least 3"
        )
    if len(nodes) <= 1:
        return errs
    engines = ha_engines()
    for grp, hosts in sorted(groups.items()):
        if grp not in engines:
            continue
        errs.extend(
            f"Group '{grp}' lists host '{host}', which is not in '{SWARM_NODE_GROUP}'"
            for host in hosts
            if host not in nodes
        )
    return errs
