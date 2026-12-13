from __future__ import annotations

import posixpath
from typing import TYPE_CHECKING, Any

from utils.networks.egress_scope import (
    LOCAL_DRIVER,
    NO_NETWORK,
    SCOPE_DRIVER,
    SHARED_NAMESPACE,
    UNKNOWN,
    Bind,
    Container,
    Identity,
    Volume,
    allowlists,
    bind_allowed,
    breaches,
    ipv4_subnets,
    volume_breaches,
)
from utils.networks.egress_scope_keys import (
    BUILD_KEYS,
    HARMLESS_SERVICE_KEYS,
    HOOKS,
    JUDGED_SERVICE_KEYS,
)
from utils.networks.render import BRIDGE_NAME_OPTION

if TYPE_CHECKING:
    from collections.abc import Mapping

PROJECT_LABEL = "com.docker.compose.project"
HOST_PATH_PREFIXES = ("/", ".", "~")


def _isolating(mode: str) -> str:
    return mode if mode == NO_NETWORK or mode.startswith(SHARED_NAMESPACE) else ""


def _caps(caps: Any) -> frozenset[str]:
    return frozenset(str(cap).upper().removeprefix("CAP_") for cap in caps or [])


def _strings(values: Any) -> tuple[str, ...]:
    return tuple(str(value) for value in values or [])


def _keys(values: Any) -> tuple[str, ...]:
    if isinstance(values, dict):
        return tuple(sorted(str(key) for key in values))
    return tuple(str(value).split("=", 1)[0] for value in values or [])


def _short_bind(volume: str) -> Bind:
    parts = str(volume).split(":")
    options = parts[2].split(",") if len(parts) > 2 else []
    return Bind(parts[0], "ro" not in options)


def _attached(container: dict[str, Any]) -> frozenset[str]:
    return frozenset((container.get("NetworkSettings") or {}).get("Networks") or {})


def _mounted_volume(mount: dict[str, Any], volumes: Mapping[str, Any]) -> Volume:
    info = volumes.get(str(mount.get("Name"))) or {}
    return Volume(
        name=str(mount.get("Name")),
        driver=str(info.get("Driver") or UNKNOWN),
        options=dict(info.get("Options") or {}),
    )


def _inspected(container: dict[str, Any], volumes: Mapping[str, Any]) -> Container:
    host = container.get("HostConfig") or {}
    mounts = container.get("Mounts") or []
    labels = (container.get("Config") or {}).get("Labels") or {}
    named = [mount for mount in mounts if mount.get("Type") == "volume"]
    return Container(
        name=str(container.get("Name", "")).lstrip("/"),
        project=str(labels.get(PROJECT_LABEL) or ""),
        mode=_isolating(str(host.get("NetworkMode", ""))),
        joined=_attached(container),
        resolvers=tuple(host.get("Dns") or ()),
        privileged=host.get("Privileged") is True,
        namespaces={
            "pid": str(host.get("PidMode") or ""),
            "ipc": str(host.get("IpcMode") or ""),
            "userns": str(host.get("UsernsMode") or ""),
            "cgroup": str(host.get("CgroupnsMode") or ""),
            "uts": str(host.get("UTSMode") or ""),
        },
        caps=_caps(host.get("CapAdd")),
        security_opt=_strings(host.get("SecurityOpt")),
        mount_types=tuple(str(mount.get("Type") or "") for mount in mounts),
        binds=tuple(
            sorted(
                {
                    Bind(str(mount.get("Source", "")), mount.get("RW") is not False)
                    for mount in mounts
                    if mount.get("Type") == "bind"
                }
                | {
                    bind
                    for bind in map(_short_bind, host.get("Binds") or [])
                    if bind.path not in {str(mount.get("Name")) for mount in named}
                },
                key=lambda bind: (bind.path, bind.writable),
            )
        ),
        volumes=tuple(_mounted_volume(mount, volumes) for mount in named),
        volumes_from=_strings(host.get("VolumesFrom")),
        devices=tuple(
            str(device.get("PathOnHost", device))
            if isinstance(device, dict)
            else str(device)
            for device in host.get("Devices") or []
        ),
        device_cgroup_rules=_strings(host.get("DeviceCgroupRules")),
        device_requests=tuple(
            str(request.get("Driver") or request.get("Capabilities") or request)
            for request in host.get("DeviceRequests") or []
        ),
        runtime=str(host.get("Runtime") or ""),
        cgroup_parent=str(host.get("CgroupParent") or ""),
        sysctls=_keys(host.get("Sysctls")),
        log_driver=str((host.get("LogConfig") or {}).get("Type") or ""),
    )


def joined_networks(containers: Any) -> list[str]:
    """Args:
    containers: the parsed ``docker inspect --type container`` output.
    """
    joined: set[str] = set()
    for container in containers or []:
        joined |= _attached(container)
    return sorted(joined)


def mounted_volumes(containers: Any) -> list[str]:
    """Args:
    containers: the parsed ``docker inspect --type container`` output.
    """
    return sorted(
        {
            str(mount.get("Name"))
            for container in containers or []
            for mount in container.get("Mounts") or []
            if mount.get("Type") == "volume"
        }
    )


def _inspected_identity(network: dict[str, Any]) -> Identity:
    return Identity(
        driver=str(network.get("Driver")),
        bridge=str((network.get("Options") or {}).get(BRIDGE_NAME_OPTION) or ""),
        subnets=ipv4_subnets(
            config.get("Subnet")
            for config in (network.get("IPAM") or {}).get("Config") or []
        ),
    )


def _running(
    containers: Any, own: Mapping, networks: Any, volumes: Any, dns: list[str]
) -> list[tuple[dict[str, Any], list[str]]]:
    scope = {
        "own": own,
        "identities": {
            str(network.get("Name")): _inspected_identity(network)
            for network in networks or []
        },
        "dns": dns,
    }
    by_name = {str(volume.get("Name")): volume for volume in volumes or []}
    return [
        (container, breaches(_inspected(container, by_name), scope))
        for container in containers or []
    ]


def inspect_findings(
    containers: Any, own: Mapping, networks: Any, volumes: Any, dns: list[str]
) -> list[str]:
    """Args:
    containers: the parsed ``docker inspect --type container`` output.
    own: see ``scope_networks`` of the rules module.
    networks: the parsed ``docker network inspect`` of ``joined_networks``.
    volumes: the parsed ``docker volume inspect`` of ``mounted_volumes``.
    dns: the scope's resolvers.
    """
    return [
        finding
        for _, found in _running(containers, own, networks, volumes, dns)
        for finding in found
    ]


def inspect_breaching(
    containers: Any, own: Mapping, networks: Any, volumes: Any, dns: list[str]
) -> list[str]:
    """Args:
        containers: see :func:`inspect_findings`.
        own: see ``scope_networks`` of the rules module.
        networks: see :func:`inspect_findings`.
        volumes: see :func:`inspect_findings`.
        dns: the scope's resolvers.

    Returns:
        The ids of the running containers that break a rule.
    """
    return [
        str(container.get("Id"))
        for container, found in _running(containers, own, networks, volumes, dns)
        if found
    ]


def _service_networks(service: dict[str, Any], declared: dict[str, Any]) -> frozenset:
    mode = str(service.get("network_mode") or "")
    if mode:
        return frozenset({mode})
    keys = service.get("networks") or {"default": None}
    return frozenset(
        str((declared.get(key) or {}).get("name") or key)
        for key in (keys if isinstance(keys, (dict, list)) else [keys])
    )


def _rendered_bind(volume: Any) -> Bind | None:
    if isinstance(volume, dict):
        if volume.get("type") != "bind":
            return None
        return Bind(
            str(volume.get("source") or ""), volume.get("read_only") is not True
        )
    bind = _short_bind(str(volume))
    return bind if bind.path.startswith(HOST_PATH_PREFIXES) else None


def _env_files(service: dict[str, Any]) -> list[str]:
    files = service.get("env_file") or []
    return [
        str(entry.get("path") or "") if isinstance(entry, dict) else str(entry)
        for entry in ([files] if isinstance(files, str) else files)
    ]


def _cache_sources(entries: Any) -> tuple[list[str], list[str]]:
    """Args:
        entries: the rendered ``cache_from`` list, image references or
            BuildKit ``key=value,...`` specs.

    Returns:
        The ``src`` of every ``type=local`` entry, ``""`` for one without, and
        every entry of another type than ``registry`` or ``local``.
    """
    reads: list[str] = []
    refused: list[str] = []
    for entry in [entries] if isinstance(entries, str) else entries or []:
        spec = str(entry)
        if "=" not in spec:
            continue
        pairs = [part.split("=", 1) for part in spec.split(",") if "=" in part]
        attributes = [(key.strip().lower(), value) for key, value in pairs]
        kinds = {value.strip().lower() for key, value in attributes if key == "type"}
        if kinds == {"local"}:
            sources = [value for key, value in attributes if key == "src"]
            reads.extend(sources or [""])
        elif kinds != {"registry"}:
            refused.append(f"build.cache_from {spec}")
    return reads, refused


def _build_reads(build: Any) -> tuple[list[str], list[str]]:
    if not build:
        return [], []
    spec = build if isinstance(build, dict) else {"context": build}
    context = str(spec.get("context") or "")
    cached, refused = _cache_sources(spec.get("cache_from"))
    reads = [context, *cached]
    if spec.get("dockerfile"):
        reads.append(posixpath.join(context, str(spec["dockerfile"])))
    unknown = [f"build.{key}" for key in sorted(set(spec) - BUILD_KEYS)]
    return reads, unknown + refused


def _requested(service: dict[str, Any]) -> tuple[str, ...]:
    reservations = (
        ((service.get("deploy") or {}).get("resources") or {}).get("reservations")
    ) or {}
    gpus = service.get("gpus")
    return (
        *(["gpus"] if gpus else []),
        *(str(device) for device in reservations.get("devices") or []),
        *(str(resource) for resource in reservations.get("generic_resources") or []),
    )


def _unknown_keys(service: dict[str, Any]) -> list[str]:
    return sorted(
        str(key)
        for key in service
        if key not in HARMLESS_SERVICE_KEYS
        and key not in JUDGED_SERVICE_KEYS
        and not str(key).startswith("x-")
    )


def _sources(entries: Any, key: str) -> tuple[str, ...]:
    return tuple(
        str(entry.get(key) or entry) if isinstance(entry, dict) else str(entry)
        for entry in entries or []
    )


def _rendered(
    name: str, project: str, service: dict[str, Any], declared: dict
) -> Container:
    resolvers = service.get("dns") or []
    binds = (_rendered_bind(volume) for volume in service.get("volumes") or [])
    builds, build_keys = _build_reads(service.get("build"))
    return Container(
        name=name,
        project=project,
        mode=_isolating(str(service.get("network_mode") or "")),
        joined=_service_networks(service, declared),
        resolvers=tuple([resolvers] if isinstance(resolvers, str) else resolvers),
        privileged=service.get("privileged") is True,
        namespaces={
            "pid": str(service.get("pid") or ""),
            "ipc": str(service.get("ipc") or ""),
            "userns": str(service.get("userns_mode") or ""),
            "cgroup": str(service.get("cgroup") or ""),
            "uts": str(service.get("uts") or ""),
        },
        caps=_caps(service.get("cap_add")),
        security_opt=_strings(service.get("security_opt")),
        binds=tuple(bind for bind in binds if bind),
        mount_types=tuple(
            str(volume.get("type") or "")
            for volume in service.get("volumes") or []
            if isinstance(volume, dict)
        ),
        reads=(*_env_files(service), *builds),
        volumes_from=_strings(service.get("volumes_from")),
        devices=_sources(service.get("devices"), "source"),
        device_cgroup_rules=_strings(service.get("device_cgroup_rules")),
        device_requests=_requested(service),
        runtime=str(service.get("runtime") or ""),
        cgroup_parent=str(service.get("cgroup_parent") or ""),
        sysctls=_keys(service.get("sysctls")),
        log_driver=str((service.get("logging") or {}).get("driver") or ""),
        hooks=tuple(hook for hook in HOOKS if service.get(hook)),
        unknown=(*_unknown_keys(service), *build_keys),
    )


def _declared_identity(network: dict[str, Any]) -> Identity:
    if network.get("external"):
        return Identity(UNKNOWN)
    return Identity(
        driver=str(network.get("driver") or SCOPE_DRIVER),
        bridge=str((network.get("driver_opts") or {}).get(BRIDGE_NAME_OPTION) or ""),
        subnets=ipv4_subnets(
            config.get("subnet")
            for config in (network.get("ipam") or {}).get("config") or []
        ),
    )


def _project_breaches(config: dict[str, Any], own: Mapping) -> list[str]:
    writable, readable = allowlists(own, str(config.get("name") or ""))
    found = []
    for name, volume in sorted((config.get("volumes") or {}).items()):
        spec = volume or {}
        found.extend(
            volume_breaches(
                "the project",
                Volume(
                    name=str(spec.get("name") or name),
                    driver=str(spec.get("driver") or LOCAL_DRIVER),
                    external=bool(spec.get("external")),
                    options=dict(spec.get("driver_opts") or {}),
                ),
                writable,
            )
        )
    for kind in ("secrets", "configs"):
        found.extend(
            f"the project's {kind} {name} reads {spec['file']}, outside its instance "
            "directory and the CA files"
            for name, spec in sorted((config.get(kind) or {}).items())
            if (spec or {}).get("file") and not bind_allowed(spec["file"], readable)
        )
    return found


def compose_findings(config: Any, own: Mapping, dns: list[str]) -> list[str]:
    """Args:
    config: the parsed ``compose config --format json`` output, every
        override file merged in and every profile enabled.
    own: see ``scope_networks`` of the rules module.
    dns: the scope's resolvers.
    """
    config = dict(config or {})
    declared = dict(config.get("networks") or {})
    scope = {
        "own": own,
        "identities": {
            str((network or {}).get("name") or key): _declared_identity(network or {})
            for key, network in declared.items()
        },
        "dns": dns,
    }
    project = str(config.get("name") or "")
    return _project_breaches(config, own) + [
        finding
        for name, service in sorted((config.get("services") or {}).items())
        for finding in breaches(_rendered(str(name), project, service, declared), scope)
    ]
