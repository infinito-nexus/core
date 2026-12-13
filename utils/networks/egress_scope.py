from __future__ import annotations

import ipaddress
import posixpath
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from utils.docker.paths_utils import get_docker_paths
from utils.roles.entity.name import entity_name

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

NO_NETWORK = "none"
HOST = "host"
SHARED_NAMESPACE = (HOST, "container:", "service:")
SCOPE_DRIVER = "bridge"
LOCAL_DRIVER = "local"
UNKNOWN = "unknown"
SAFE_CAPS = frozenset(
    {"CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID", "NET_BIND_SERVICE"}
)
SAFE_SECURITY_OPTS = frozenset(
    {"no-new-privileges", "no-new-privileges:true", "no-new-privileges=true"}
)
SAFE_NAMESPACE_MODES = {
    "pid": frozenset({""}),
    "ipc": frozenset({"", "private", "none"}),
    "uts": frozenset({""}),
    "cgroup": frozenset({"", "private"}),
    "userns": frozenset({""}),
}
SAFE_RUNTIMES = frozenset({"", "runc"})
SAFE_LOG_DRIVERS = frozenset({"", "journald", "json-file", "local", "none"})
SAFE_MOUNT_TYPES = frozenset({"bind", "volume", "tmpfs", "image"})
BIND_VOLUME_OPTIONS = frozenset({"type", "o", "device"})
DATA_DIRECTORIES = ("config", "volumes")


@dataclass(frozen=True)
class Bind:
    """Args:
    path: the host path.
    writable: whether the container may write it.
    """

    path: str
    writable: bool = True


@dataclass(frozen=True)
class Identity:
    """Args:
    driver: the network driver, ``UNKNOWN`` for an external network.
    bridge: the kernel name of its bridge interface.
    subnets: its IPv4 IPAM subnets, normalised.
    """

    driver: str
    bridge: str = ""
    subnets: tuple[str, ...] = ()


@dataclass(frozen=True)
class Volume:
    """Args:
    name: the volume name.
    driver: its driver, ``UNKNOWN`` when the view could not read it.
    external: whether the compose configuration declares it external.
    options: its driver options.
    """

    name: str
    driver: str = LOCAL_DRIVER
    external: bool = False
    options: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Container:
    """Args:
    name: the container or service name.
    project: its compose project, ``""`` when the view has one project.
    mode: its network mode, ``""`` when it joins networks instead.
    joined: the names of the networks it joins.
    resolvers: the resolvers it uses.
    privileged: whether it runs privileged.
    namespaces: ``pid``, ``ipc``, ``userns``, ``cgroup`` and ``uts`` to
        the mode each runs in.
    caps: the capabilities it adds, upper case without ``CAP_``.
    security_opt: its security options.
    binds: the host paths it bind-mounts.
    mount_types: the type of every mount it declares.
    reads: the host files compose reads for it (env files, build
        context and Dockerfile).
    volumes: the named volumes it mounts.
    volumes_from: the containers or services whose volumes it shares.
    devices: the host devices it maps.
    device_cgroup_rules: the device cgroup rules it adds.
    device_requests: the devices it requests (``gpus``, reserved
        devices, ``DeviceRequests``).
    runtime: its OCI runtime, ``""`` for the default.
    cgroup_parent: its cgroup parent, ``""`` for the default.
    sysctls: the sysctls it sets.
    log_driver: its logging driver, ``""`` for the default.
    hooks: the lifecycle hooks it declares.
    unknown: the configuration keys the rules do not know.
    """

    name: str
    project: str = ""
    mode: str = ""
    joined: frozenset[str] = frozenset()
    resolvers: tuple[str, ...] = ()
    privileged: bool = False
    namespaces: dict[str, str] = field(default_factory=dict)
    caps: frozenset[str] = frozenset()
    security_opt: tuple[str, ...] = ()
    binds: tuple[Bind, ...] = ()
    mount_types: tuple[str, ...] = ()
    reads: tuple[str, ...] = ()
    volumes: tuple[Volume, ...] = ()
    volumes_from: tuple[str, ...] = ()
    devices: tuple[str, ...] = ()
    device_cgroup_rules: tuple[str, ...] = ()
    device_requests: tuple[str, ...] = ()
    runtime: str = ""
    cgroup_parent: str = ""
    sysctls: tuple[str, ...] = ()
    log_driver: str = ""
    hooks: tuple[str, ...] = ()
    unknown: tuple[str, ...] = ()


def _normal(path: str) -> str:
    if not path.startswith("/"):
        return path
    return "/" + posixpath.normpath(path).lstrip("/")


def _within(path: str, parent: str) -> bool:
    return path == parent or path.startswith(parent.rstrip("/") + "/")


def bind_allowed(path: str, allowed: Iterable[str]) -> bool:
    """Args:
    path: the host path a container binds.
    allowed: allowlist entries; one ending in ``/`` admits its whole
        tree, any other exactly that file.
    """
    normal = _normal(str(path))
    if not normal.startswith("/"):
        return False
    return any(
        _within(normal, _normal(entry))
        if entry.endswith("/")
        else normal == _normal(entry)
        for entry in allowed
    )


def _subnet(value: Any) -> str:
    try:
        return str(ipaddress.ip_network(str(value), strict=False))
    except ValueError:
        return f"invalid {value}"


def ipv4_subnets(values: Iterable[Any]) -> tuple[str, ...]:
    """Args:
        values: the subnet values a view read, empty ones skipped.

    Returns:
        The IPv4 subnets among them, normalised and sorted.
    """
    subnets = (_subnet(value) for value in values if value)
    return tuple(sorted(subnet for subnet in subnets if ":" not in subnet))


def scope_networks(
    roles: Iterable[str],
    bridges: Mapping[str, str],
    subnets: Mapping[str, Any],
    compositions: str,
    files: Iterable[str],
) -> dict[str, dict[str, Any]]:
    """Args:
        roles: the scoped role ids.
        bridges: role id to the kernel name of its scope bridge.
        subnets: role id to its ``networks.local.subnet``.
        compositions: ``DIR_COMPOSITIONS``, the root of the instance
            directories.
        files: the host files every scoped container may bind read-only, the
            CA trust files of ``CA_TRUST_HOST_FILES``.

    Returns:
        Scope network name to the ``bridge``, ``subnet``, ``writable`` and
        ``readable`` paths its role's containers must keep to.
    """
    trusted = [str(path) for path in files if path]
    scopes = {}
    for role in roles:
        directories = get_docker_paths(role, compositions)["directories"]
        scopes[entity_name(role)] = {
            "bridge": str(bridges.get(role) or ""),
            "subnet": str(subnets.get(role) or ""),
            "writable": [directories[kind] for kind in DATA_DIRECTORIES],
            "readable": [directories["instance"], *trusted],
        }
    return scopes


def _identity_breaches(name: str, net: str, actual: Identity, want: Mapping) -> list:
    found = []
    if actual.driver != SCOPE_DRIVER:
        found.append(f"{name} joins {net}, whose driver {actual.driver} is not bridge")
    if actual.bridge != want["bridge"]:
        found.append(
            f"{name} joins {net}, whose bridge {actual.bridge or 'unnamed'} is not "
            f"the scope's {want['bridge']}"
        )
    if actual.subnets != (_subnet(want["subnet"]),):
        found.append(
            f"{name} joins {net}, whose subnets {list(actual.subnets)} are not the "
            f"scope's {want['subnet']}"
        )
    return found


def volume_breaches(owner: str, volume: Volume, allowed: Iterable[str]) -> list[str]:
    """Args:
    owner: the container, service or project naming it.
    volume: the volume as one view read it.
    allowed: the writable allowlist its device must lie in, see
        :func:`bind_allowed`.
    """
    if volume.external:
        return [f"{owner} uses the external volume {volume.name}"]
    if volume.driver != LOCAL_DRIVER:
        return [f"{owner} uses volume {volume.name} with driver {volume.driver}"]
    options = volume.options
    if not options or (
        set(options) <= BIND_VOLUME_OPTIONS
        and options.get("type", "none") == "none"
        and bind_allowed(options.get("device", ""), allowed)
    ):
        return []
    return [
        f"{owner} mounts volume {volume.name} with driver options {sorted(options)}"
    ]


def allowlists(own: Mapping, project: str = "") -> tuple[list[str], list[str]]:
    """Args:
        own: see :func:`scope_networks`.
        project: the compose project, ``""`` or an unknown one for the union
            of every scope's lists.

    Returns:
        The writable and the read-only bind allowlist of the project.
    """
    wants = [own[project]] if project in own else list(own.values())
    writable = [entry for want in wants for entry in want["writable"]]
    return writable, writable + [entry for want in wants for entry in want["readable"]]


def _host_breaches(container: Container, writable: list, readable: list) -> list:
    name = container.name
    found = [
        f"{name} uses the mount type {kind or 'unset'}"
        for kind in container.mount_types
        if kind not in SAFE_MOUNT_TYPES
    ]
    found.extend(
        f"{name} binds {bind.path} read-write, outside its data directories"
        for bind in container.binds
        if bind.writable and not bind_allowed(bind.path, writable)
    )
    found.extend(
        f"{name} binds {bind.path}, outside its instance directory and the CA files"
        for bind in container.binds
        if not bind.writable and not bind_allowed(bind.path, readable)
    )
    found.extend(
        f"{name} has compose read {path}, outside its instance directory"
        for path in container.reads
        if not bind_allowed(path, readable)
    )
    for volume in container.volumes:
        found.extend(volume_breaches(name, volume, writable))
    return found


def _engine_breaches(container: Container) -> list[str]:
    name = container.name
    found = [f"{name} requests the device {x}" for x in container.device_requests]
    if container.runtime not in SAFE_RUNTIMES:
        found.append(f"{name} runs the runtime {container.runtime}")
    if container.cgroup_parent:
        found.append(f"{name} sets the cgroup parent {container.cgroup_parent}")
    found.extend(f"{name} sets the sysctl {x}" for x in container.sysctls)
    if container.log_driver not in SAFE_LOG_DRIVERS:
        found.append(f"{name} logs through the driver {container.log_driver}")
    found.extend(f"{name} declares the hook {x}" for x in container.hooks)
    found.extend(f"{name} sets the unknown key {x}" for x in container.unknown)
    return found


def _confinement_breaches(container: Container, own: Mapping) -> list[str]:
    name = container.name
    found = [f"{name} runs privileged"] if container.privileged else []
    found.extend(
        f"{name} runs its {kind} namespace in mode {mode}"
        for kind, mode in sorted(container.namespaces.items())
        if mode not in SAFE_NAMESPACE_MODES.get(kind, ())
    )
    found.extend(
        f"{name} adds the capability {cap}"
        for cap in sorted(container.caps - SAFE_CAPS)
    )
    found.extend(
        f"{name} sets the security option {option}"
        for option in container.security_opt
        if option.strip().lower() not in SAFE_SECURITY_OPTS
    )
    found.extend(f"{name} shares the volumes of {x}" for x in container.volumes_from)
    found.extend(f"{name} maps the host device {x}" for x in container.devices)
    found.extend(
        f"{name} adds the device cgroup rule {x}" for x in container.device_cgroup_rules
    )
    found.extend(_engine_breaches(container))
    return found + _host_breaches(container, *allowlists(own, container.project))


def breaches(container: Container, scope: dict[str, Any]) -> list[str]:
    """Args:
    container: the container as one view read it.
    scope: ``own`` (scope network name to the ``bridge``, ``subnet``,
        ``writable`` and ``readable`` its role keeps to, see
        :func:`scope_networks`), ``identities`` (network name to its
        ``Identity`` as the view read it) and ``dns`` (the scope's
        resolvers).
    """
    own = scope["own"]
    name = container.name
    found = _confinement_breaches(container, own)
    if container.mode == NO_NETWORK:
        return found
    if container.mode.startswith(SHARED_NAMESPACE):
        return [*found, f"{name} shares the namespace of network mode {container.mode}"]
    if not container.joined & set(own):
        found.append(f"{name} joins no scope network")
    found.extend(
        f"{name} joins {net}, which is not a scope network"
        for net in sorted(container.joined - set(own))
    )
    for net in sorted(container.joined & set(own)):
        actual = scope["identities"].get(net, Identity(UNKNOWN))
        found.extend(_identity_breaches(name, net, actual, own[net]))
    if sorted(container.resolvers) != sorted(scope["dns"]):
        found.append(f"{name} does not resolve through the scope's resolvers only")
    return found
