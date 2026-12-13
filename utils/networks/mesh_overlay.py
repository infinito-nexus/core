from __future__ import annotations

import ipaddress
import json
import re
from typing import TYPE_CHECKING, Any

from utils.networks.mesh import IPV4_FAMILY, IPV6_FAMILY, ipv6_addresses

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

OVERLAY_KEY = "overlay"
IPV4_OVERLAY = "ipv4"
DUAL_OVERLAY = "dual"
FORWARDS_KEY = "forwards"
FORWARD_SOURCES_KEY = "sources"
FORWARD_RANGES_KEY = "ranges"
CHAIN_PREFIX = "mesh_"


def overlay_of(interface: Mapping[str, Any]) -> str:
    """The families inside an interface's tunnel, ``"dual"`` or ``""`` for IPv4.

    Args:
        interface: one entry of this role's ``networks.interfaces``, or one
            mesh declaration.
    """
    value = interface.get(OVERLAY_KEY)
    if value is None or value in ("", IPV4_OVERLAY):
        return ""
    if value != DUAL_OVERLAY:
        raise ValueError(
            f"mesh '{interface.get('name')}' sets {OVERLAY_KEY} to {value!r}; "
            f"only {IPV4_OVERLAY!r} or {DUAL_OVERLAY!r} is accepted, or leave it "
            "out for IPv4"
        )
    return DUAL_OVERLAY


def interface_addresses(interface: Mapping[str, Any]) -> list[str]:
    """The addresses an interface holds, each with its subnet's prefix length.

    Args:
        interface: one entry of this role's ``networks.interfaces``; a
            ``dual`` one also holds ``address6`` inside ``subnet6``.
    """
    pairs = [(interface["address"], interface["subnet"])]
    if overlay_of(interface):
        if not interface.get("address6") or not interface.get("subnet6"):
            raise ValueError(
                f"mesh '{interface.get('name')}' is a {DUAL_OVERLAY} overlay "
                "without an IPv6 tunnel address: run "
                "cli.administration.inventory.mesh over this deploy's inventories"
            )
        pairs.append((interface["address6"], interface["subnet6"]))
    return [
        str(
            ipaddress.ip_interface(
                f"{address}/{ipaddress.ip_network(subnet, strict=True).prefixlen}"
            )
        )
        for address, subnet in pairs
    ]


def readdressed(live: str, interface: Mapping[str, Any]) -> bool:
    """Whether a live interface holds other addresses than it is rendered with.

    Args:
        live: the output of ``ip -j address show dev <mesh>``; link-local
            addresses are left out.
        interface: one entry of this role's ``networks.interfaces``.
    """
    held = {
        str(ipaddress.ip_interface(f"{entry['local']}/{entry['prefixlen']}"))
        for link in json.loads(live or "[]")
        for entry in link.get("addr_info", [])
        if entry.get("scope") != "link"
    }
    return held != set(interface_addresses(interface))


def tunnel_addresses(peers: Iterable[Mapping[str, Any]]) -> list[str]:
    """Every tunnel address of ``peers``: each IPv4 one, then its IPv6 one.

    Args:
        peers: peer entries of this role's ``networks.interfaces``; a peer
            of a ``dual`` mesh also carries ``address6``.
    """
    return [
        str(address)
        for peer in peers
        for address in (peer.get("address"), peer.get("address6"))
        if address
    ]


def mtu_probe(
    address: str, overlay_mtu: int, ping: str, ipv4_bytes: int, ipv6_bytes: int
) -> list[str]:
    """The ping proving that an overlay-sized packet reaches ``address`` whole.

    Args:
        address: a peer's tunnel address of either family.
        overlay_mtu: the largest packet the overlay sends.
        ping: the iputils ping binary.
        ipv4_bytes: the IPv4 and ICMP header bytes the payload leaves room for.
        ipv6_bytes: the IPv6 and ICMPv6 header bytes, taken for an IPv6
            address.
    """
    ipv6 = bool(ipv6_addresses([address]))
    header = int(ipv6_bytes) if ipv6 else int(ipv4_bytes)
    return [
        str(ping),
        "-6" if ipv6 else "-4",
        "-c",
        "2",
        "-W",
        "2",
        "-M",
        "do",
        "-s",
        str(int(overlay_mtu) - header),
        str(address),
    ]


def _of_version(entries: Iterable[str], family: int) -> list[str]:
    return [
        str(network)
        for network in (ipaddress.ip_network(entry, strict=True) for entry in entries)
        if network.version == family
    ]


def forwarded(interface: Mapping[str, Any], family: int) -> list[dict[str, list[str]]]:
    """What a hub forwards on ``interface`` in one family, source by source.

    Args:
        interface: one entry of this role's ``networks.interfaces``; only a
            hub's carries ``forwards``, each rule naming the spoke addresses
            in ``sources`` and the ranges they route through the hub in
            ``ranges``.
        family: 4 or 6.

    Returns:
        One ``{"sources": [...], "ranges": [...]}`` per rule with both
        sides holding networks of ``family``.
    """
    version = int(family)
    if version not in (IPV4_FAMILY, IPV6_FAMILY):
        raise ValueError(f"family is {IPV4_FAMILY} or {IPV6_FAMILY}, got {family!r}")
    if not interface.get("is_hub"):
        return []
    rules = []
    for rule in interface.get(FORWARDS_KEY) or []:
        sources = _of_version(rule[FORWARD_SOURCES_KEY], version)
        ranges = _of_version(rule[FORWARD_RANGES_KEY], version)
        if sources and ranges:
            rules.append({FORWARD_SOURCES_KEY: sources, FORWARD_RANGES_KEY: ranges})
    return rules


def chain_name(mesh: str) -> str:
    """The nft chain that bounds what arrives on ``mesh``.

    Args:
        mesh: the mesh name, which is also its interface name.
    """
    return CHAIN_PREFIX + re.sub(r"[^a-zA-Z0-9_]", "_", str(mesh))
