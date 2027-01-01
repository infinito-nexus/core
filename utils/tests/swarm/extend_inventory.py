#!/usr/bin/env python3
"""Extend the provisioned test inventory with host-topology placements
plus the dep-walked ``placement: manager`` set, so the static
validator (running before ansible) finds every group the swarm deploy
will use.

The dep walk delegates to ``derive_includes`` so the group set matches
the provisioned include/credential closure.

Node base names are the SPOT in default.env (shared with scripts/tests/deploy/swarm/utils/topology/base.sh);
only the SWARM_NAME prefix is applied here so host names match the
containers. The env get() keeps SWARM_NAME import-safe; main() enforces it
at run time.

The backup host is NOT appended to the cluster inventory: it lives in a
sibling ``backup.yml`` next to ``INV_PATH`` (same host_vars dir), deployed
as a second play after the cluster one. Without a svc-swarm-node group that
play resolves DEPLOYMENT_MODE=compose and IS_STACK_HOST=true on the backup
host, so the backup roles run without cluster-membership special cases.

Inputs (env): ``APP_ID``, ``INV_PATH`` (default ``/tmp/inv/devices.yml``).
Optional ``INFINITO_APP_VARIANTS`` (consumed by ``derive_includes``),
``INFINITO_SWARM_DB_TOPOLOGY`` (``standalone`` or ``ha`` lab shape) and
``SWARM_DATA_FORM`` (``standalone`` keeps the engines on the first manager of
an ``ha`` lab).
"""

from __future__ import annotations

import os
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.env.parser import parse_static_env
from utils.roles.db.instances import ha_engines
from utils.roles.meta_lookup import get_role_placement
from utils.tests.swarm.backup_repos import repo_placements
from utils.tests.swarm.derive_includes import applications_for_round, derive_includes
from utils.tests.swarm.proxmox_host import (
    INVENTORY as PROXMOX_INVENTORY,
)
from utils.tests.swarm.proxmox_host import (
    PROXMOX_APP,
    runs_on_proxmox_host,
    split_off_proxmox_host,
)
from utils.tests.swarm.shape import TOPOLOGY_KEY, node_shape

_DOCKER_VARS: dict[str, str] = {
    "ansible_connection": "docker_cached",
    "ansible_python_interpreter": "/usr/bin/python3",
    "ansible_user": "root",
}

_NAMES = parse_static_env(PROJECT_ROOT / "default.env")
_PREFIX = f"{os.environ['SWARM_NAME']}-" if os.environ.get("SWARM_NAME") else ""
_NFS_SERVER = f"{_PREFIX}{_NAMES['INFINITO_SWARM_NFS_NAME']}"
_BACKUP = f"{_PREFIX}{_NAMES['INFINITO_SWARM_BACKUP_NAME']}"


def mesh_enabled() -> bool:
    return (os.environ.get("INFINITO_SWARM_VPN") or "").strip().lower() == "true"


def lab_shape(topology: str, *, prefix: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return the swarm managers and workers of one lab shape.

    Args:
        topology: ``standalone`` (1 manager + 2 workers) or ``ha``
            (3 managers + 1 spare worker).
        prefix: the ``SWARM_NAME-`` prefix applied to every node name.

    Returns:
        ``(managers, workers)``; the first manager is the stack host.
    """
    return node_shape(_NAMES, topology, prefix=prefix)


_MANAGERS, _WORKERS = lab_shape(
    os.environ.get(TOPOLOGY_KEY) or _NAMES[TOPOLOGY_KEY],
    prefix=_PREFIX,
)
_MANAGER = _MANAGERS[0]
SWARM_NODES = (*_MANAGERS, *_WORKERS)
PROXMOX_HOST = f"{_PREFIX}{_NAMES['INFINITO_SWARM_PROXMOX_NAME']}"


def _on_proxmox_host(app_id: str) -> bool:
    return app_id == PROXMOX_APP and runs_on_proxmox_host(
        app_id, applications_for_round()
    )


def _host_topology(
    app_id: str,
    managers: tuple[str, ...] = _MANAGERS,
    workers: tuple[str, ...] = _WORKERS,
) -> list[tuple[str, str]]:
    """Return the ``(group, host)`` pairs of the lab's node and app groups.

    Swarm schedules app replicas onto any node their placement allows, while
    the app's bind sources only reach the hosts of its own group, so an app
    that may run anywhere joins every node: an HA lab's extra managers carry
    its bind sources as well. A manager-placed app stays on the stack host
    only, because some of them force the compose form there.

    Args:
        app_id: the round's primary application.
        managers: the lab's managers, the stack host first.
        workers: the lab's workers.

    Returns:
        The ``(group, host)`` pairs.
    """
    nodes = (*managers, *workers)
    app_hosts: list[tuple[str, str]] = []
    if not _on_proxmox_host(app_id):
        app_hosts.append((app_id, managers[0]))
    if (
        app_hosts
        and app_id != "svc-swarm-manager"
        and get_role_placement(app_id) != "manager"
    ):
        app_hosts.extend((app_id, n) for n in (*managers[1:], *workers))
    mesh_hosts: list[tuple[str, str]] = []
    if mesh_enabled():
        mesh_hosts = [
            *[("svc-net-wireguard", n) for n in nodes],
            ("svc-net-wireguard", _NFS_SERVER),
        ]
    return [
        *[("svc-swarm-node", n) for n in nodes],
        *[("svc-swarm-manager", m) for m in managers],
        *[("svc-storage-nfs-client", n) for n in nodes],
        ("svc-storage-nfs-server", _NFS_SERVER),
        *mesh_hosts,
        *app_hosts,
    ]


def _placement_dep_groups(
    app_id: str, managers: tuple[str, ...] = _MANAGERS
) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    engines = ha_engines()
    for role_name in derive_includes(app_id):
        if role_name in engines and len(managers) > 1:
            pairs.extend((role_name, m) for m in managers)
        elif get_role_placement(role_name) == "manager":
            pairs.append((role_name, managers[0]))
    return pairs


def _sandbox_workers(app_id: str) -> tuple[str, ...]:
    """Return the workers that may carry the kata-capable label.

    Args:
        app_id: the round's primary application.

    Returns:
        Every worker when the app itself is sandboxed, otherwise one.
    """
    services = (applications_for_round().get(app_id) or {}).get("services") or {}
    return (
        _WORKERS
        if ((services.get("kata") or {}).get("enabled")) is True
        else _WORKERS[-1:]
    )


def main() -> int:
    if not os.environ.get("SWARM_NAME"):
        raise SystemExit("extend_inventory: SWARM_NAME is required (cluster id)")
    app_id = os.environ["APP_ID"]
    # nocheck: environ-get-default  swarm-test base: matrix.py exports INV_PATH per round, a contributor running this step standalone gets the same /tmp/inv base the routine scripts use
    inv_path = Path(os.environ.get("INV_PATH", "/tmp/inv/devices.yml"))  # noqa: S108 - ephemeral swarm-test inventory path, overridable via INV_PATH

    closure = derive_includes(app_id)
    engine_hosts = (
        _MANAGERS[:1]
        if os.environ.get("SWARM_DATA_FORM") == "standalone"
        else _MANAGERS
    )
    group_hosts = _host_topology(app_id) + _placement_dep_groups(app_id, engine_hosts)
    if "svc-virt-kata" in closure:
        group_hosts.extend(
            ("svc-virt-kata", host) for host in (_MANAGER, *_sandbox_workers(app_id))
        )
    group_hosts.extend(
        repo_placements(
            app_closure=closure,
            nfs_closure=derive_includes("svc-storage-nfs-server"),
            manager=_MANAGER,
            nfs_server=_NFS_SERVER,
        )
    )

    inv = load_yaml_any(str(inv_path), default_if_missing={})
    inv.setdefault("all", {}).setdefault("children", {})
    children = inv["all"]["children"]

    for group, host in group_hosts:
        children.setdefault(group, {}).setdefault("hosts", {})
        children[group]["hosts"][host] = dict(_DOCKER_VARS)

    sibling = (
        split_off_proxmox_host(children, app_id, PROXMOX_HOST, _DOCKER_VARS)
        if _on_proxmox_host(app_id)
        else None
    )

    dump_yaml(str(inv_path), inv)
    print(inv_path.read_text())  # nocheck: cache-read — re-reads the file just written

    if sibling is not None:
        if mesh_enabled():
            sibling["svc-net-wireguard"] = {"hosts": {PROXMOX_HOST: dict(_DOCKER_VARS)}}
        proxmox_path = inv_path.parent / PROXMOX_INVENTORY
        dump_yaml(str(proxmox_path), {"all": {"children": sibling}})
        print(proxmox_path.read_text())  # nocheck: cache-read
        drop_network_mode(inv_path.parent, PROXMOX_HOST)

    backup_inv = {
        "all": {
            "children": {
                group: {"hosts": {_BACKUP: dict(_DOCKER_VARS)}}
                for group in (
                    "svc-bkp-remote-2-local",
                    "svc-bkp-local-2-device",
                    *(("svc-net-wireguard",) if mesh_enabled() else ()),
                )
            }
        }
    }
    backup_path = inv_path.parent / "backup.yml"
    dump_yaml(str(backup_path), backup_inv)
    print(backup_path.read_text())  # nocheck: cache-read

    drop_backup_network_mode(inv_path.parent)
    return 0


def drop_backup_network_mode(inv_dir: str | Path) -> None:
    """
    Args:
        inv_dir: the inventory directory holding ``host_vars``.
    """
    drop_network_mode(inv_dir, _BACKUP)


def drop_network_mode(inv_dir: str | Path, host: str) -> None:
    """
    Args:
        inv_dir: the inventory directory holding ``host_vars``.
        host: a non-swarm lab host whose vars were copied from the manager.
    """
    path = Path(inv_dir) / "host_vars" / f"{host}.yml"
    variables = load_yaml_any(str(path), default_if_missing={})
    if variables.pop("NETWORK_MODE", None) is not None:
        dump_yaml(str(path), variables)


if __name__ == "__main__":
    raise SystemExit(main())
