from __future__ import annotations

import re

from ansible.errors import AnsibleFilterError

INTERFACE = re.compile(r"[a-z][a-z0-9]{0,14}")
CONTAINER = "container"
DEVICE = "wifi"
PROJECT_KEY = "restricted.devices.nic"
NETWORKS_KEY = "restricted.networks.access"


def _wifi(instance: object) -> object:
    devices = instance.get("devices") if isinstance(instance, dict) else None
    return devices.get(DEVICE) if isinstance(devices, dict) else None


def _instance_errors(name: str, instance: object, owners: dict) -> list[str]:
    where = f"services.incus.instances.{name}.devices.{DEVICE}"
    wifi = _wifi(instance)
    if wifi is None:
        return []
    if not isinstance(wifi, str) or not INTERFACE.fullmatch(wifi):
        return [f"{where} {wifi!r} is no host interface name such as wlan0"]
    errors = []
    if instance.get("type") != CONTAINER:
        errors.append(f"{where} needs a container; a VM cannot take a wireless phy")
    owner = owners.setdefault(wifi, where)
    if owner != where:
        errors.append(f"{where} claims host interface {wifi}, which {owner} holds")
    return errors


def incus_wifi_errors(instances: object) -> list[str]:
    """Args:
        instances: ``services.incus.instances``.

    Returns:
        One message per ``devices.wifi`` that names no interface, sits on a
        virtual machine or claims an interface another instance holds; empty
        when every one is valid.
    """
    if not isinstance(instances, dict):
        return []
    owners: dict[str, str] = {}
    return [
        error
        for name, instance in instances.items()
        for error in _instance_errors(name, instance, owners)
    ]


def incus_wifi_devices(name: str, instance: dict) -> dict[str, dict[str, str]]:
    """Args:
        name: the instance's name.
        instance: its declaration in ``services.incus.instances``.

    Returns:
        The physical NIC ``wifi`` that moves the host interface ``devices.wifi``
        with its wireless phy into the container under the same name; empty
        without ``devices.wifi``.
    """
    errors = _instance_errors(name, instance, {})
    if errors:
        raise AnsibleFilterError("; ".join(errors))
    wifi = _wifi(instance)
    if wifi is None:
        return {}
    return {
        DEVICE: {"type": "nic", "nictype": "physical", "parent": wifi, "name": wifi}
    }


def incus_wifi_project(name: str, instance: dict, network: dict) -> dict[str, str]:
    """Args:
        name: the instance's name.
        instance: its declaration in ``services.incus.instances``.
        network: ``services.incus.instance_network``.

    Returns:
        For the project ``home-<name>`` while the instance lists
        ``devices.wifi``: ``restricted.devices.nic: allow`` and
        ``restricted.networks.access`` naming the instance network and the
        host interface, which Incus counts as an unmanaged network; else
        nothing, so the managed-only defaults of ``incus_instance_project``
        hold.
    """
    if not incus_wifi_devices(name, instance):
        return {}
    return {
        PROJECT_KEY: "allow",
        NETWORKS_KEY: f"{network['name']},{_wifi(instance)}",
    }


def incus_wifi_interfaces(instances: object) -> list[str]:
    """Args:
        instances: ``services.incus.instances``, already validated.

    Returns:
        The host interfaces some instance takes as ``devices.wifi``.
    """
    if not isinstance(instances, dict):
        return []
    return sorted({wifi for wifi in map(_wifi, instances.values()) if wifi})


class FilterModule:
    def filters(self):
        return {
            "incus_wifi_errors": incus_wifi_errors,
            "incus_wifi_devices": incus_wifi_devices,
            "incus_wifi_project": incus_wifi_project,
            "incus_wifi_interfaces": incus_wifi_interfaces,
        }
