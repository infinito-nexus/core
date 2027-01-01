"""The keys of a Compose service the Kubernetes backend knows, and those it refuses."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from utils.kubernetes.compose import pairs
from utils.kubernetes.errors import RenderError, unsupported

_EVERY_USER = "every user of the pod may write there"
WITHOUT_EFFECT = {
    "container_name": "a pod is addressed by its labels",
    "deploy.labels": "Docker metadata",
    "labels": "Docker metadata",
    "logging": "the node agent collects the container's output",
    "pull_policy": "the image tag decides",
    "sysctls.net.ipv6.conf.all.disable_ipv6": "the pod network decides which "
    "addresses exist",
    "tmpfs.gid": _EVERY_USER,
    "tmpfs.mode": _EVERY_USER,
    "tmpfs.uid": _EVERY_USER,
    "volumes.tmpfs.mode": _EVERY_USER,
}
_READ_ELSEWHERE = frozenset(
    {"build", "depends_on", "expose", "networks", "pids_limit", "restart"}
)
_UNSUPPORTED = {
    "cgroup": "needs a declared privileged exception",
    "cgroup_parent": "Kubernetes owns the cgroup hierarchy",
    "devices": "needs a device plugin or a declared privileged exception",
    "dns": "the cluster DNS serves every pod",
    "network_mode": "needs a declared network exception",
    "pid": "needs a declared privileged exception",
    "privileged": "needs a declared privileged exception",
    "ulimits": "Kubernetes has no per-container ulimit",
}
_TRANSLATED = frozenset(
    {
        "cap_add",
        "cap_drop",
        "command",
        "configs",
        "cpus",
        "deploy",
        "entrypoint",
        "env_file",
        "environment",
        "extra_hosts",
        "group_add",
        "healthcheck",
        "hostname",
        "image",
        "init",
        "mem_limit",
        "mem_reservation",
        "ports",
        "profiles",
        "read_only",
        "runtime",
        "secrets",
        "security_opt",
        "shm_size",
        "stop_grace_period",
        "stop_signal",
        "sysctls",
        "tmpfs",
        "user",
        "volumes",
        "working_dir",
    }
)
_KNOWN = _TRANSLATED | _READ_ELSEWHERE | _UNSUPPORTED.keys()
_FILE_KEYS = frozenset({"gid", "mode", "source", "target", "uid"})
_NESTED = {
    "configs": _FILE_KEYS,
    "depends_on": frozenset({"condition", "required"}),
    "deploy": frozenset({"mode", "replicas", "resources", "restart_policy"}),
    "deploy.restart_policy": frozenset({"condition"}),
    "env_file": frozenset({"path"}),
    "healthcheck": frozenset(
        {
            "disable",
            "interval",
            "retries",
            "start_interval",
            "start_period",
            "test",
            "timeout",
        }
    ),
    "ports": frozenset({"host_ip", "mode", "protocol", "published", "target"}),
    "secrets": _FILE_KEYS,
    "tmpfs": frozenset({"exec", "rw", "size"}),
    "volumes": frozenset({"read_only", "source", "target", "tmpfs", "type"}),
    "volumes.tmpfs": frozenset({"size"}),
}
_MOUNT_OPTIONS = frozenset({"ro", "rw", ""})
_UNKNOWN = "the backend does not know this key"


def scratch_options(item: Any) -> dict[str, str]:
    """
    Args:
        item: an entry of ``tmpfs``, such as ``/run:size=16m,exec``.

    Returns:
        Its options.
    """
    options = str(item).partition(":")[2].split(",")
    return dict(option.partition("=")[::2] for option in options if option)


def _entries(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def _nested(service: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """
    Args:
        service: the definition of a Compose service.

    Yields:
        Each section with every key an entry below it carries.
    """
    sections = {section: _entries(service.get(section)) for section in _NESTED}
    waited_for = service.get("depends_on")
    if isinstance(waited_for, Mapping):
        sections["depends_on"] = [*waited_for.values()]
    sections["deploy.restart_policy"] = [
        item.get("restart_policy")
        for item in sections["deploy"]
        if isinstance(item, Mapping)
    ]
    sections["tmpfs"] = [
        scratch_options(item) for item in _entries(service.get("tmpfs") or [])
    ]
    sections["volumes.tmpfs"] = [
        item.get("tmpfs") for item in sections["volumes"] if isinstance(item, Mapping)
    ]
    for section, entries in sections.items():
        for entry in entries:
            for key in entry if isinstance(entry, Mapping) else ():
                yield section, key


def without_effect(service: Mapping[str, Any]) -> dict[str, str]:
    """
    Args:
        service: the definition of a Compose service.

    Returns:
        Why a key it carries has no effect in a cluster, by the key.
    """
    sysctls = pairs(service.get("sysctls"), "=", "sysctls")
    given = {
        *(key for key, value in service.items() if value),
        *(f"{section}.{key}" for section, key in _nested(service)),
        *(f"sysctls.{key}" for key in sysctls),
    }
    return {key: why for key, why in WITHOUT_EFFECT.items() if key in given}


def check_volumes(role: str, volumes: Mapping[str, Any]) -> None:
    """
    Args:
        role: the role id, for an error.
        volumes: the volumes the Compose document declares.

    Raises:
        RenderError: one asks for more than a name of its own, such as a driver.
    """
    for volume, entry in volumes.items():
        for key, value in (entry or {}).items():
            if key != "name" and value:
                raise RenderError(
                    f"{role}: volume {volume!r}: key {key!r}: the inventory names "
                    "the storage class of every volume"
                )


def check_keys(
    role: str, name: str, service: Mapping[str, Any], pids_limit: int
) -> None:
    """
    Args:
        role: the role id, for an error.
        name: the Compose service.
        service: its definition.
        pids_limit: how many processes the cluster grants one pod.

    Raises:
        RenderError: the service carries a key without a translation, or asks for
            more processes than the cluster grants.
    """
    for key, value in service.items():
        if key in _UNSUPPORTED and value not in (None, "", False, [], {}):
            raise unsupported(role, name, key, _UNSUPPORTED[key])
        if key not in _KNOWN and key not in WITHOUT_EFFECT:
            raise unsupported(role, name, key, _UNKNOWN)
    for section, key in _nested(service):
        path = f"{section}.{key}"
        if key not in _NESTED[section] and path not in WITHOUT_EFFECT:
            raise unsupported(role, name, path, _UNKNOWN)
    for item in service.get("volumes") or []:
        options = "" if isinstance(item, Mapping) else item.partition(":")[2]
        for option in options.partition(":")[2].split(","):
            if option not in _MOUNT_OPTIONS:
                raise unsupported(role, name, f"volumes.{option}", _UNKNOWN)
    processes = int(service.get("pids_limit") or 0)
    if not 0 <= processes <= pids_limit:
        raise unsupported(
            role,
            name,
            "pids_limit",
            f"{processes}, but the cluster grants a pod {pids_limit}",
        )
    attached = service.get("networks")
    for network, entry in attached.items() if isinstance(attached, Mapping) else ():
        if entry:
            raise unsupported(
                role,
                name,
                f"networks.{network}",
                "only a bare attachment is translated",
            )
