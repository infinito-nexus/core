from __future__ import annotations

import base64
import binascii
import ipaddress
import re
from collections.abc import Mapping
from typing import Any

PROTOCOLS: tuple[str, ...] = ("tcp", "udp")
KEY_BYTES = 32
PORT_RANGE = range(1, 65536)
IPV6_HINT = "the provider's IPv6 is not carried, list IPv4 only"

_LABEL = re.compile(r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)$")


class ProfileCheck:
    def __init__(self) -> None:
        self.found: list[str] = []

    def refuse(self, path: str, reason: str) -> None:
        self.found.append(f"{path} {reason}")

    def keys(self, value: Any, path: str, keys: tuple[str, ...]) -> bool:
        if not isinstance(value, Mapping):
            self.refuse(path, f"must be a mapping with {', '.join(keys)}")
            return False
        unknown = sorted(str(key) for key in value if key not in keys)
        missing = [key for key in keys if key not in value]
        for key in unknown:
            self.refuse(
                f"{path}.{key}", f"is not a known key; allowed: {', '.join(keys)}"
            )
        for key in missing:
            self.refuse(f"{path}.{key}", "is missing")
        return not unknown and not missing

    def items(self, value: Any, path: str) -> list[Any]:
        if not isinstance(value, (list, tuple)):
            self.refuse(path, f"must be a list, got {value!r}")
            return []
        return list(value)

    def entries(
        self, value: Any, path: str, keys: tuple[str, ...]
    ) -> list[tuple[str, Mapping[str, Any]]]:
        listed = self.items(value, path)
        return [
            (f"{path}[{index}]", entry)
            for index, entry in enumerate(listed)
            if self.keys(entry, f"{path}[{index}]", keys)
        ]

    def port(self, value: Any, path: str) -> int | None:
        if isinstance(value, bool) or not isinstance(value, int):
            self.refuse(path, f"must be a port number, got {value!r}")
            return None
        if value not in PORT_RANGE:
            self.refuse(path, f"must lie between 1 and 65535, got {value}")
            return None
        return value

    def protocol(self, value: Any, path: str) -> str | None:
        if value not in PROTOCOLS:
            self.refuse(path, f"must be one of {', '.join(PROTOCOLS)}, got {value!r}")
            return None
        return str(value)

    def ipv4_address(self, value: Any, path: str) -> ipaddress.IPv4Address | None:
        try:
            parsed = ipaddress.ip_address(str(value).strip())
        except ValueError:
            self.refuse(path, f"is not an IPv4 address: {value!r}")
            return None
        if parsed.version != 4:
            self.refuse(path, f"is the IPv6 address {value!r}; {IPV6_HINT}")
            return None
        return parsed

    def network(self, value: Any, path: str) -> ipaddress.IPv4Network | None:
        text = str(value).strip()
        try:
            parsed = ipaddress.ip_network(text, strict=False)
        except ValueError:
            self.refuse(path, f"is not an IPv4 network: {value!r}")
            return None
        if parsed.version != 4:
            self.refuse(path, f"is the IPv6 network {value!r}; {IPV6_HINT}")
            return None
        if parsed.network_address != ipaddress.ip_interface(text).ip:
            self.refuse(path, f"has host bits set; write the network as {parsed}")
            return None
        return parsed

    def interface_address(self, value: Any, path: str) -> None:
        text = str(value).strip()
        try:
            parsed = ipaddress.ip_interface(text)
        except ValueError:
            self.refuse(path, f"is not an IPv4 address with prefix: {value!r}")
            return
        if parsed.version != 4:
            self.refuse(path, f"is the IPv6 address {value!r}; {IPV6_HINT}")
        elif "/" not in text:
            self.refuse(path, f"carries no prefix length: {value!r}")

    def key(self, value: Any, path: str, required: bool) -> None:
        if value in ("", None):
            if required:
                self.refuse(path, "is empty, but an enabled provider needs it")
            return
        text = str(value)
        try:
            raw = base64.b64decode(text, validate=True)
        except (binascii.Error, ValueError):
            raw = b""
        if len(raw) != KEY_BYTES or base64.b64encode(raw).decode() != text:
            self.refuse(path, f"is not {KEY_BYTES} bytes of base64")

    def host(self, value: Any, path: str) -> None:
        text = str(value).strip() if isinstance(value, str) else ""
        if not text:
            self.refuse(path, f"must name the provider's endpoint, got {value!r}")
            return
        try:
            parsed = ipaddress.ip_address(text)
        except ValueError:
            parsed = None
        if parsed is not None:
            if parsed.version != 4:
                self.refuse(path, f"is the IPv6 address {text!r}; {IPV6_HINT}")
            return
        labels = text.rstrip(".").split(".")
        if not all(_LABEL.match(label) for label in labels) or labels[-1].isdigit():
            self.refuse(path, f"is neither a host name nor an IPv4 address: {text!r}")


def gateway_findings(containers: Any, own_networks: list[str]) -> list[str]:
    """Args:
        containers: the parsed container inspection of the containers on the
            scope networks.
        own_networks: the network names of ``scope.roles``.

    Returns:
        One line per container that routes out, or may, through another
        network, naming that network.
    """
    found = []
    for container in containers or []:
        name = str(container.get("Name", "")).lstrip("/")
        networks = (container.get("NetworkSettings") or {}).get("Networks") or {}
        own = [networks[net] for net in own_networks if net in networks]
        others = {
            net: settings
            for net, settings in networks.items()
            if net not in own_networks and settings.get("Gateway")
        }
        floor = max((settings.get("GwPriority", 0) for settings in own), default=None)
        for net, settings in sorted(others.items()):
            if (
                floor is None
                or "GwPriority" not in settings
                or settings["GwPriority"] >= floor
            ):
                found.append(
                    f"{name} may route out through {net} beside its scope network"
                )
    return found
