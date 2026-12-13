from __future__ import annotations

import ipaddress
import re

from ansible.errors import AnsibleFilterError

ENDPOINT = re.compile(r"(tcp|udp):([0-9.]+):([0-9]{1,5})")
ENDS = ("listen", "connect")
CONTAINER = "container"
PROJECT_KEY = "restricted.devices.proxy"


def _endpoint(value: object) -> tuple[str, str, int] | None:
    match = ENDPOINT.fullmatch(str(value))
    if not match:
        return None
    try:
        address = ipaddress.IPv4Address(match[2])
    except ValueError:
        return None
    port = int(match[3])
    return (match[1], str(address), port) if 0 < port < 65536 else None


def _proxies(instance: object) -> object:
    devices = instance.get("devices") if isinstance(instance, dict) else None
    return (devices.get("proxy") if isinstance(devices, dict) else None) or []


def _entry_errors(where: str, entry: object) -> list[str]:
    if not isinstance(entry, dict):
        return [f"{where} is no mapping of listen and connect"]
    errors = [
        f"{where}.{end} {entry.get(end)!r} is not tcp|udp:<ipv4>:<port 1-65535>"
        for end in ENDS
        if _endpoint(entry.get(end)) is None
    ]
    if not errors and _endpoint(entry["listen"])[0] != _endpoint(entry["connect"])[0]:
        errors.append(f"{where} listens and connects over different protocols")
    return errors


def _instance_errors(name: str, instance: object, owners: dict) -> list[str]:
    prefix = f"services.incus.instances.{name}.devices.proxy"
    proxies = _proxies(instance)
    if not isinstance(proxies, list):
        return [f"{prefix} is no list"]
    errors = []
    if proxies and instance.get("type") != CONTAINER:
        errors.append(
            f"{prefix} needs a container; a VM takes a proxy in NAT mode only"
        )
    for index, entry in enumerate(proxies):
        where = f"{prefix}[{index}]"
        entry_errors = _entry_errors(where, entry)
        errors += entry_errors
        if entry_errors:
            continue
        protocol, _, port = _endpoint(entry["listen"])
        owner = owners.setdefault((protocol, port), where)
        if owner != where:
            errors.append(
                f"{where} listens on host {protocol} port {port}, which {owner} holds"
            )
    return errors


def incus_proxy_errors(instances: object) -> list[str]:
    """Args:
        instances: ``services.incus.instances``.

    Returns:
        One message per malformed ``devices.proxy`` entry, per proxy on a
        virtual machine and per host protocol and port a second proxy of the
        host listens on; empty when every proxy is valid.
    """
    if not isinstance(instances, dict):
        return []
    owners: dict[tuple[str, int], str] = {}
    return [
        error
        for name, instance in instances.items()
        for error in _instance_errors(name, instance, owners)
    ]


def incus_proxy_devices(name: str, instance: dict) -> dict[str, dict[str, str]]:
    """Args:
        name: the instance's name.
        instance: its declaration in ``services.incus.instances``.

    Returns:
        One Incus ``proxy`` device ``proxy<index>`` per ``devices.proxy``
        entry, both ends written as ``<protocol>:<ipv4>:<port>``.
    """
    errors = _instance_errors(name, instance, {})
    if errors:
        raise AnsibleFilterError("; ".join(errors))
    return {
        f"proxy{index}": {
            "type": "proxy",
            **{end: ":".join(map(str, _endpoint(entry[end]))) for end in ENDS},
        }
        for index, entry in enumerate(_proxies(instance))
    }


def incus_proxy_project(name: str, instance: dict) -> dict[str, str]:
    """Args:
        name: the instance's name.
        instance: its declaration in ``services.incus.instances``.

    Returns:
        ``restricted.devices.proxy`` of the project ``home-<name>``: ``allow``
        only when the instance lists a proxy.
    """
    return {PROJECT_KEY: "allow" if incus_proxy_devices(name, instance) else "block"}


class FilterModule:
    def filters(self):
        return {
            "incus_proxy_errors": incus_proxy_errors,
            "incus_proxy_devices": incus_proxy_devices,
            "incus_proxy_project": incus_proxy_project,
        }
