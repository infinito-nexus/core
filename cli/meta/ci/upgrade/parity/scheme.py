from __future__ import annotations

import ipaddress
import re
from typing import TYPE_CHECKING

from utils.cache.files import read_text
from utils.networks.address import subnet_address_regex

if TYPE_CHECKING:
    from pathlib import Path

    from .diffs import FileChange

IPV4_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d{1,2}))?(?![\d.])")
SUBNET_LINE_RE = re.compile(
    r"^\s*(?:-\s+)?subnet:\s*[\"']?(?P<subnet>\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})[\"']?\s*$"
)

Move = tuple[ipaddress.IPv4Network, ipaddress.IPv4Network]


def read_networks(listing: str | Path) -> dict[str, ipaddress.IPv4Network]:
    """Args:
        listing: one ``<name> <subnet>...`` line per Docker network.

    Returns:
        the first IPv4 subnet of every network that has one, by name.
    """
    networks = {}
    for line in read_text(str(listing)).splitlines():
        name, *subnets = line.split()
        ipv4 = [
            ipaddress.ip_network(subnet)
            for subnet in subnets
            if ipaddress.ip_network(subnet).version == 4
        ]
        if ipv4:
            networks[name] = ipv4[0]
    return networks


def moves(
    before: dict[str, ipaddress.IPv4Network], after: dict[str, ipaddress.IPv4Network]
) -> list[Move]:
    """Returns: (old, new) subnet of every network both listings hold on different subnets."""
    return [
        (before[name], after[name])
        for name in sorted(before.keys() & after.keys())
        if before[name] != after[name]
    ]


def declared_moves(changes: dict[str, FileChange]) -> list[Move]:
    """Returns: (old, new) of every ``subnet:`` a rendered file swapped for another,
    paired in file order; a file whose removed and added subnets differ in count
    pairs none, since its order says nothing."""
    found = []
    for change in changes.values():
        sides: dict[str, list[ipaddress.IPv4Network]] = {"-": [], "+": []}
        for sign, text, _number in change.remaining():
            match = SUBNET_LINE_RE.match(text)
            if match:
                sides[sign].append(ipaddress.IPv4Network(match["subnet"]))
        if len(sides["-"]) == len(sides["+"]):
            found.extend(zip(sides["-"], sides["+"], strict=True))
    return found


def into_pool(found: list[Move], pool: ipaddress.IPv4Network) -> list[Move]:
    """Returns: the distinct moves that land in ``pool`` at the same prefix length."""
    return sorted(
        {
            (old, new)
            for old, new in found
            if old != new and new.subnet_of(pool) and old.prefixlen == new.prefixlen
        }
    )


def translate(text: str, along: list[Move]) -> str:
    """Args:
        text: a rendered line of the release.
        along: the subnet moves.

    Returns:
        the line with every IPv4 address and subnet of a moved network at its
        offset in the new subnet, and every ``subnet_address_regex`` of a moved
        subnet as that of the new one; addresses outside every moved network stay.
    """
    regexes = {
        subnet_address_regex(str(old)): subnet_address_regex(str(new))
        for old, new in along
    }
    if regexes:
        text = re.sub(
            "|".join(re.escape(old) for old in sorted(regexes, key=len, reverse=True)),
            lambda match: regexes[match[0]],
            text,
        )

    def replace(match: re.Match) -> str:
        address = ipaddress.IPv4Address(match[1])
        prefix = match[2]
        for old, new in along:
            if address not in old:
                continue
            moved = new.network_address + (int(address) - int(old.network_address))
            if moved not in new:
                return match[0]
            if prefix is None:
                return str(moved)
            if address == old.network_address and int(prefix) == old.prefixlen:
                return str(new)
            return f"{moved}/{prefix}"
        return match[0]

    return IPV4_RE.sub(replace, text)
