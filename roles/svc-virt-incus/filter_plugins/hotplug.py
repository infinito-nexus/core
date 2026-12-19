from __future__ import annotations

import re

from ansible.errors import AnsibleFilterError

USB_ID = re.compile(r"[0-9a-f]{4}:[0-9a-f]{4}")
CONTAINER = "container"
DEVICE = "hotplug"
PROJECT_KEY = "restricted.devices.unix-hotplug"


def _devices(instance: object) -> dict:
    devices = instance.get("devices") if isinstance(instance, dict) else None
    return devices if isinstance(devices, dict) else {}


def _instance_errors(name: str, instance: object) -> list[str]:
    where = f"services.incus.instances.{name}.devices.{DEVICE}"
    ids = _devices(instance).get(DEVICE)
    if not ids:
        return []
    if not isinstance(ids, list) or not all(
        isinstance(usb, str) and USB_ID.fullmatch(usb) for usb in ids
    ):
        return [f"{where} {ids!r} lists no USB ids such as 05e3:0011"]
    if instance.get("type") != CONTAINER:
        return [f"{where} needs a container; a VM cannot take unix-hotplug"]
    return []


def incus_hotplug_errors(instances: object) -> list[str]:
    """Args:
        instances: ``services.incus.instances``.

    Returns:
        One message per ``devices.hotplug`` that lists no lowercase
        ``vendor:product`` USB ids or sits on a virtual machine; empty when
        every one is valid.
    """
    if not isinstance(instances, dict):
        return []
    return [
        error
        for name, instance in instances.items()
        for error in _instance_errors(name, instance)
    ]


def incus_hotplug_devices(name: str, instance: dict) -> dict[str, dict[str, str]]:
    """Args:
        name: the instance's name.
        instance: its declaration in ``services.incus.instances``.

    Returns:
        One ``unix-hotplug`` device ``hotplug<n>`` per USB id in
        ``devices.hotplug``: Incus passes every character node of that USB
        device, whatever number the kernel gives it, and adds or drops it
        while the device is plugged in or out; owned by ``devices.gid`` when
        set; empty without ``devices.hotplug``.
    """
    errors = _instance_errors(name, instance)
    if errors:
        raise AnsibleFilterError("; ".join(errors))
    devices = _devices(instance)
    owner = {} if devices.get("gid") is None else {"gid": str(devices["gid"])}
    rendered = {}
    for index, usb in enumerate(devices.get(DEVICE) or []):
        vendor, product = usb.split(":")
        rendered[f"{DEVICE}{index}"] = {
            "type": "unix-hotplug",
            "vendorid": vendor,
            "productid": product,
            **owner,
        }
    return rendered


def incus_hotplug_project(name: str, instance: dict) -> dict[str, str]:
    """Args:
        name: the instance's name.
        instance: its declaration in ``services.incus.instances``.

    Returns:
        ``restricted.devices.unix-hotplug`` for the project ``home-<name>``:
        ``allow`` while the instance lists ``devices.hotplug``, else ``block``.
    """
    return {PROJECT_KEY: "allow" if incus_hotplug_devices(name, instance) else "block"}


class FilterModule:
    def filters(self):
        return {
            "incus_hotplug_errors": incus_hotplug_errors,
            "incus_hotplug_devices": incus_hotplug_devices,
            "incus_hotplug_project": incus_hotplug_project,
        }
