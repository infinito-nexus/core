from __future__ import annotations

import ipaddress
import posixpath
import re

from ansible.errors import AnsibleFilterError

NAME = re.compile(r"[a-z][a-z0-9-]{0,30}")
USB_PAIR = re.compile(r"[0-9a-f]{4}:[0-9a-f]{4}")
VIRTUAL_MACHINE = "virtual-machine"
CONTAINER = "container"
TYPES = (VIRTUAL_MACHINE, CONTAINER)
LIMITS = ("cpu", "memory", "disk")
BOOLEANS = {"true": True, "false": False}
INTERNAL_CONFIG = ("volatile.", "image.")
PROJECT_KEYS = ("restricted", "limits.")
PROTOCOLS = ("tcp", "udp")
SWITCHES = {
    "autostart": True,
    "nesting": False,
    "secure_boot": True,
    "snapshot_certificate": False,
    "gpu": False,
    "readonly": False,
}


def _flag(value: object, setting: str, errors: list[str]) -> bool:
    if isinstance(value, bool):
        return value
    parsed = BOOLEANS.get(str(value).strip().lower())
    if parsed is None:
        errors.append(f"{setting} is {value!r}, not true or false")
        return False
    return parsed


def _switch(
    mapping: dict, key: str, errors: list[str] | None = None, setting: str = ""
) -> bool:
    """Args:
        mapping: an instance, its ``devices`` or its ``shared_directory``.
        key: an optional switch of ``SWITCHES``; absent, it takes its default.
        errors: collects a value that is no boolean; None once validated.
        setting: the inventory path named in that error.

    Returns:
        The switch as a boolean.
    """
    return _flag(
        mapping.get(key, SWITCHES[key]),
        setting or key,
        [] if errors is None else errors,
    )


def _text(value: object) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)


def _absolute(path: object) -> bool:
    text = str(path or "")
    return text.startswith("/") and posixpath.normpath(text) == text


def _shared_errors(prefix: str, shared: object) -> list[str]:
    if shared is None:
        return []
    if not isinstance(shared, dict):
        return [
            (
                f"{prefix}.shared_directory is {type(shared).__name__}; an instance "
                "gets one shared directory, a mapping of source, path and readonly"
            )
        ]
    errors = [
        f"{prefix}.shared_directory.{key} {shared.get(key)!r} is no absolute, normalised path"
        for key in ("source", "path")
        if not _absolute(shared.get(key))
    ]
    _switch(shared, "readonly", errors, f"{prefix}.shared_directory.readonly")
    return errors


def _device_errors(prefix: str, kind: str, devices: object) -> list[str]:
    if not isinstance(devices, dict):
        return [f"{prefix}.devices is no mapping"]
    errors: list[str] = []
    gpu = _switch(devices, "gpu", errors, f"{prefix}.devices.gpu")
    unix_char = devices.get("unix_char") or []
    usb = devices.get("usb") or []
    errors += _device_list_errors(prefix, unix_char, usb)
    gid = devices.get("gid")
    if gid is not None and not _group_id(gid):
        errors.append(f"{prefix}.devices.gid {gid!r} is no group id from 0 to 65535")
    if kind == VIRTUAL_MACHINE:
        errors += _vm_device_errors(prefix, gpu, unix_char)
        if gid is not None:
            errors.append(f"{prefix}.devices.gid needs a container")
    return errors


def _group_id(value: object) -> bool:
    return (
        isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 65535
    )


def _device_list_errors(prefix: str, unix_char: object, usb: object) -> list[str]:
    errors = []
    if not isinstance(unix_char, list) or not all(_absolute(p) for p in unix_char):
        errors.append(
            f"{prefix}.devices.unix_char {unix_char!r} lists no absolute paths"
        )
    if not isinstance(usb, list) or not all(
        USB_PAIR.fullmatch(str(pair)) for pair in usb
    ):
        errors.append(
            f"{prefix}.devices.usb {usb!r} holds a pair that is not vvvv:pppp in lowercase hex"
        )
    return errors


def _vm_device_errors(prefix: str, gpu: bool, unix_char: object) -> list[str]:
    errors = []
    if gpu:
        errors.append(
            f"{prefix}.devices.gpu needs a container; a VM cannot take /dev/dri"
        )
    if unix_char:
        errors.append(f"{prefix}.devices.unix_char needs a container")
    return errors


def _lan_egress_errors(prefix: str, rules: object) -> list[str]:
    if not isinstance(rules, list):
        return [f"{prefix}.lan_egress is no list"]
    errors = []
    for index, rule in enumerate(rules):
        where = f"{prefix}.lan_egress[{index}]"
        if not isinstance(rule, dict):
            errors.append(f"{where} is no mapping of cidr, proto and port")
            continue
        try:
            ipaddress.IPv4Network(str(rule.get("cidr")))
        except ValueError:
            errors.append(f"{where}.cidr {rule.get('cidr')!r} is no IPv4 network")
        if rule.get("proto") not in PROTOCOLS:
            errors.append(f"{where}.proto {rule.get('proto')!r} is not tcp or udp")
        port = rule.get("port")
        if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
            errors.append(f"{where}.port {port!r} is no port number")
    return errors


def _instance_errors(name: str, instance: object) -> list[str]:
    prefix = f"services.incus.instances.{name}"
    if not NAME.fullmatch(str(name)):
        return [f"{prefix}: the name does not match ^[a-z][a-z0-9-]{{0,30}}$"]
    if not isinstance(instance, dict):
        return [f"{prefix} is no mapping"]
    kind = instance.get("type")
    if kind not in TYPES:
        return [f"{prefix}.type is {kind!r}, not one of {', '.join(TYPES)}"]
    return (
        _base_errors(prefix, instance)
        + _device_errors(prefix, kind, instance.get("devices") or {})
        + _shared_errors(prefix, instance.get("shared_directory"))
        + _setting_errors(prefix, kind, instance)
    )


def _base_errors(prefix: str, instance: dict) -> list[str]:
    errors: list[str] = []
    if not str(instance.get("image") or "").strip():
        errors.append(f"{prefix}.image names no image")
    limits = instance.get("limits")
    if not isinstance(limits, dict) or any(
        not str(limits.get(key) or "").strip() for key in LIMITS
    ):
        errors.append(f"{prefix}.limits needs {', '.join(LIMITS)}")
    try:
        ipaddress.IPv4Address(str(instance.get("ipv4")))
    except ValueError:
        errors.append(f"{prefix}.ipv4 {instance.get('ipv4')!r} is no IPv4 address")
    return errors


def _setting_errors(prefix: str, kind: str, instance: dict) -> list[str]:
    errors: list[str] = []
    nesting = _switch(instance, "nesting", errors, f"{prefix}.nesting")
    if kind == VIRTUAL_MACHINE and nesting:
        errors.append(f"{prefix}.nesting needs a container")
    _switch(instance, "autostart", errors, f"{prefix}.autostart")
    errors += _lan_egress_errors(prefix, instance.get("lan_egress") or [])
    if "secure_boot" in instance:
        _flag(instance["secure_boot"], f"{prefix}.secure_boot", errors)
        if kind == CONTAINER:
            errors.append(f"{prefix}.secure_boot needs a virtual-machine")
    _switch(instance, "snapshot_certificate", errors, f"{prefix}.snapshot_certificate")
    for key, minimum in (("snapshot_keep", 1), ("snapshot_protect", 0)):
        if key in instance and not _count(instance[key], minimum):
            errors.append(
                f"{prefix}.{key} is {instance[key]!r},"
                f" not a whole number of at least {minimum}"
            )
    return errors


def _count(value: object, minimum: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def incus_instance_errors(instances: dict) -> list[str]:
    """Args:
        instances: ``services.incus.instances``.

    Returns:
        One message per invalid declaration, empty when every instance is valid.
    """
    if not isinstance(instances, dict):
        return ["services.incus.instances is no mapping"]
    return [
        error
        for name, instance in instances.items()
        for error in _instance_errors(name, instance)
    ]


def _checked(name: str, instance: dict) -> dict:
    errors = _instance_errors(name, instance)
    if errors:
        raise AnsibleFilterError("; ".join(errors))
    return instance


def _devices(instance: dict) -> dict:
    return instance.get("devices") or {}


def incus_instance_project(name: str, instance: dict, network: dict) -> dict[str, str]:
    """Args:
        name: the instance's name.
        instance: its declaration in ``services.incus.instances``.
        network: ``services.incus.instance_network``.

    Returns:
        The config of the project ``home-<name>``: unprivileged, no low-level
        options, one instance on the instance network, snapshots allowed and
        each device kind allowed only when the instance lists such a device.
    """
    instance = _checked(name, instance)
    devices = _devices(instance)
    shared = instance.get("shared_directory")

    def allowed(present: object) -> str:
        return "allow" if present else "block"

    return {
        "restricted": "true",
        "restricted.containers.privilege": "unprivileged",
        "restricted.containers.lowlevel": "block",
        "restricted.virtual-machines.lowlevel": "block",
        "restricted.containers.nesting": allowed(_switch(instance, "nesting")),
        "restricted.devices.gpu": allowed(_switch(devices, "gpu")),
        "restricted.devices.unix-char": allowed(devices.get("unix_char")),
        "restricted.devices.usb": allowed(devices.get("usb")),
        "restricted.devices.disk": "allow" if shared else "managed",
        "restricted.devices.disk.paths": shared["source"] if shared else "",
        "restricted.devices.nic": "managed",
        "restricted.networks.access": network["name"],
        "restricted.snapshots": "allow",
        "limits.instances": "1",
    }


def incus_instance_config(name: str, instance: dict) -> dict[str, str]:
    """Args:
        name: the instance's name.
        instance: its declaration in ``services.incus.instances``.

    Returns:
        The instance config: autostart, CPU and memory limits, for a
        container ``security.nesting`` and for a virtual machine
        ``security.secureboot``, on unless ``secure_boot`` is false.
    """
    instance = _checked(name, instance)
    config = {
        "boot.autostart": _text(_switch(instance, "autostart")),
        "limits.cpu": _text(instance["limits"]["cpu"]),
        "limits.memory": _text(instance["limits"]["memory"]),
    }
    if instance["type"] == CONTAINER:
        config["security.nesting"] = _text(_switch(instance, "nesting"))
    else:
        config["security.secureboot"] = _text(_switch(instance, "secure_boot"))
    return config


def incus_instance_devices(
    name: str, instance: dict, network: dict, pool: str
) -> dict[str, dict[str, str]]:
    """Args:
        name: the instance's name.
        instance: its declaration in ``services.incus.instances``.
        network: ``services.incus.instance_network``.
        pool: the storage pool of the root disk.

    Returns:
        Exactly the devices the instance declares: its root disk, a filtered
        NIC with the static address, the GPU, each character device, each USB
        device, the last three owned by ``devices.gid`` when set, and the one
        shared directory.
    """
    instance = _checked(name, instance)
    devices = _devices(instance)
    rendered: dict[str, dict[str, str]] = {
        "root": {
            "type": "disk",
            "path": "/",
            "pool": str(pool),
            "size": _text(instance["limits"]["disk"]),
        },
        "eth0": {
            "type": "nic",
            "name": "eth0",
            "network": network["name"],
            "ipv4.address": str(instance["ipv4"]),
            "security.mac_filtering": "true",
            "security.ipv4_filtering": "true",
            "security.port_isolation": "true",
        },
    }
    owner = {} if devices.get("gid") is None else {"gid": str(devices["gid"])}
    if _switch(devices, "gpu"):
        rendered["gpu"] = {"type": "gpu", "gputype": "physical", **owner}
    for index, path in enumerate(devices.get("unix_char") or []):
        rendered[f"unix-char{index}"] = {
            "type": "unix-char",
            "path": str(path),
            "required": "false",
            **owner,
        }
    for index, pair in enumerate(devices.get("usb") or []):
        vendor, product = str(pair).split(":")
        rendered[f"usb{index}"] = {
            "type": "usb",
            "vendorid": vendor,
            "productid": product,
            **owner,
        }
    shared = instance.get("shared_directory")
    if shared:
        rendered["shared"] = {
            "type": "disk",
            "source": shared["source"],
            "path": shared["path"],
            "readonly": _text(_switch(shared, "readonly")),
        }
    return rendered


def incus_instance_wanted(
    current: dict, config: dict, devices: dict
) -> dict[str, object]:
    """Args:
        current: ``incus query /1.0/instances/<name>?project=<project>``.
        config: the rendered ``incus_instance_config``.
        devices: the rendered ``incus_instance_devices``.

    Returns:
        The body to PUT: the current instance with exactly the declared config
        plus the keys Incus keeps for itself, exactly the declared devices and
        no profile.
    """
    internal = {
        key: value
        for key, value in current["config"].items()
        if key.startswith(INTERNAL_CONFIG)
    }
    return {
        **current,
        "config": {**internal, **config},
        "devices": devices,
        "profiles": [],
    }


def incus_project_strays(current: dict, wanted: dict) -> list[str]:
    """Args:
        current: the project's config as Incus holds it.
        wanted: the rendered ``incus_instance_project``.

    Returns:
        The restriction and limit keys the project holds but the role does not
        render; ``features.*`` stay.
    """
    return sorted(
        key
        for key in current or {}
        if key.startswith(PROJECT_KEYS) and key not in wanted
    )


def incus_lan_egress(instances: dict) -> list[dict[str, object]]:
    """Args:
        instances: ``services.incus.instances``.

    Returns:
        One ``{"saddr", "daddr", "proto", "port"}`` per declared
        ``lan_egress`` entry: the instance's address may reach that port of
        that private network.
    """
    return [
        {
            "saddr": str(instance["ipv4"]),
            "daddr": str(ipaddress.IPv4Network(str(rule["cidr"]))),
            "proto": rule["proto"],
            "port": rule["port"],
        }
        for name, declared in instances.items()
        for instance in [_checked(name, declared)]
        for rule in instance.get("lan_egress") or []
    ]


def incus_instance_records(instances: dict) -> str:
    """Args:
        instances: ``services.incus.instances``.

    Returns:
        One ``name|type|cpu|memory|autostart|gpu|usb|unix_char|image`` record
        per instance, space separated.
    """
    records = []
    for name, declared in instances.items():
        instance = _checked(name, declared)
        devices = _devices(instance)
        fields = [
            name,
            instance["type"],
            instance["limits"]["cpu"],
            instance["limits"]["memory"],
            _text(_switch(instance, "autostart")),
            _text(_switch(devices, "gpu")),
            ",".join(devices.get("usb") or []),
            ",".join(devices.get("unix_char") or []),
            instance["image"],
        ]
        records.append("|".join(str(field) for field in fields))
    return " ".join(records)


def incus_snapshot_instances(instances: dict) -> list[str]:
    """Args:
        instances: ``services.incus.instances``.

    Returns:
        The instances whose ``snapshot_certificate`` reads as true.
    """
    return [
        name
        for name, instance in instances.items()
        if isinstance(instance, dict) and _switch(instance, "snapshot_certificate")
    ]


def incus_snapshot_grants(
    names: list,
    certificates: list,
    project_prefix: str,
    certificate_prefix: str,
    marker: str,
) -> list[dict[str, str]]:
    """Args:
        names: the instances with ``snapshot_certificate`` on.
        certificates: ``incus query /1.0/certificates?recursion=1``.
        project_prefix: the prefix of an instance's project, ``home-``.
        certificate_prefix: the prefix of a snapshot certificate's name, ``snap-``.
        marker: the description the role writes on each trust entry it creates.

    Returns:
        ``{"fingerprint", "project", "instance"}`` per trusted snapshot
        certificate the role created that is restricted to exactly its
        instance's project.
    """
    return [
        {
            "fingerprint": certificate["fingerprint"],
            "project": f"{project_prefix}{name}",
            "instance": name,
        }
        for name in names
        for certificate in certificates
        if certificate["name"] == f"{certificate_prefix}{name}"
        and certificate["description"] == marker
        and certificate["restricted"] is True
        and certificate["projects"] == [f"{project_prefix}{name}"]
    ]


class FilterModule:
    def filters(self):
        return {
            "incus_instance_errors": incus_instance_errors,
            "incus_instance_project": incus_instance_project,
            "incus_instance_config": incus_instance_config,
            "incus_instance_devices": incus_instance_devices,
            "incus_instance_wanted": incus_instance_wanted,
            "incus_instance_records": incus_instance_records,
            "incus_lan_egress": incus_lan_egress,
            "incus_project_strays": incus_project_strays,
            "incus_snapshot_instances": incus_snapshot_instances,
            "incus_snapshot_grants": incus_snapshot_grants,
        }
