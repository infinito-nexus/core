from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Iterator, Mapping
from typing import Any

APPLICATION_ID = "svc-net-wireguard"
HUB_ROLE = "svc-swarm-manager"
MESHES_KEY = "meshes"
INTERFACES_KEY = "interfaces"
HUB_KEY = "hub"
ROAMING_KEY = "roaming"
UNDERLAY_KEY = "underlay"
IPV6_UNDERLAY = "ipv6"
REJECT_AFTER_TIME = 180


def _networks(applications: Any, role: str) -> Mapping[str, Any]:
    if not isinstance(applications, Mapping):
        return {}
    networks = (applications.get(role) or {}).get("networks") or {}
    return networks if isinstance(networks, Mapping) else {}


def _listed(applications: Any, role: str, key: str) -> list[Any]:
    value = _networks(applications, role).get(key)
    return list(value) if isinstance(value, (list, tuple)) else []


def declared_meshes(applications: Any) -> list[Mapping[str, Any]]:
    return [
        entry
        for entry in _listed(applications, APPLICATION_ID, MESHES_KEY)
        if isinstance(entry, Mapping)
    ]


def declared_hub(applications: Any) -> str:
    """The host a host's ``applications`` names as the hub, or ``""``.

    Args:
        applications: the host's ``applications`` block.
    """
    value = _networks(applications, APPLICATION_ID).get(HUB_KEY)
    if value is None or value == "":
        return ""
    if not isinstance(value, str):
        raise TypeError(
            f"{APPLICATION_ID}.networks.{HUB_KEY} names a host, got {value!r}"
        )
    return value


def is_roaming(applications: Any) -> bool:
    """Whether a host's ``applications`` marks it as a roaming spoke.

    Args:
        applications: the host's ``applications`` block.
    """
    value = _networks(applications, APPLICATION_ID).get(ROAMING_KEY)
    if value is None:
        return False
    if not isinstance(value, bool):
        raise TypeError(
            f"{APPLICATION_ID}.networks.{ROAMING_KEY} is true or false, got {value!r}"
        )
    return value


def joined_meshes(applications: Any, roles: Iterable[str]) -> dict[str, list[str]]:
    """Mesh name to the roles that put the host into it.

    Args:
        applications: the host's ``applications`` block.
        roles: the role groups the host belongs to; a name in this role's
            own ``networks.meshes`` joins too, a mapping there declares.
    """
    joined: dict[str, list[str]] = {}
    for role in roles:
        for name in _listed(applications, role, MESHES_KEY):
            if role == APPLICATION_ID and isinstance(name, Mapping):
                continue
            joined.setdefault(str(name), []).append(role)
    return joined


def interfaces(applications: Any) -> list[Mapping[str, Any]]:
    return [
        entry
        for entry in _listed(applications, APPLICATION_ID, INTERFACES_KEY)
        if isinstance(entry, Mapping)
    ]


def owned_interface(
    applications: Any, host: str, mesh: str
) -> Mapping[str, Any] | None:
    for entry in interfaces(applications):
        if entry.get("name") == mesh and entry.get("host") == host:
            return entry
    return None


def address_on(applications: Any, host: str, mesh: str) -> str:
    entry = owned_interface(applications, host, mesh) or {}
    address = entry.get("address")
    return address if isinstance(address, str) else ""


def _peers(interface: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    listed = interface.get("peers")
    if not isinstance(listed, (list, tuple)):
        return []
    return [peer for peer in listed if isinstance(peer, Mapping)]


def is_full(interface: Mapping[str, Any]) -> bool:
    return not interface.get("is_hub") and not any(
        peer.get("is_hub") for peer in _peers(interface)
    )


def listens(interface: Mapping[str, Any]) -> bool:
    return bool(interface.get("is_hub")) or is_full(interface)


def dialled_peers(interface: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    peers = _peers(interface)
    if is_full(interface):
        return peers
    return [peer for peer in peers if peer.get("is_hub")]


def _first_answers(lookups: Iterable[Mapping[str, Any]]) -> Iterator[tuple[str, str]]:
    for lookup in lookups:
        fields = str(lookup["stdout"]).split()
        if fields:
            yield str(lookup["endpoint"]), fields[0]


def underlay(lookups: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """Endpoint name to the IPv4 address the dialling host resolved it to.

    Args:
        lookups: one result per dialled endpoint, each holding the
            ``endpoint`` it looked up and the ``stdout`` of
            ``getent ahostsv4 <endpoint>`` on the dialling host; a name whose
            first answer is no IPv4 address is left out.
    """
    resolved: dict[str, str] = {}
    for endpoint, answer in _first_answers(lookups):
        try:
            address = ipaddress.IPv4Address(answer)
        except ValueError:
            continue
        resolved[endpoint] = str(address)
    return resolved


def underlay_ipv6(lookups: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """Endpoint name to the IPv6 address the dialling host resolved it to.

    Args:
        lookups: one result per dialled endpoint, each holding the
            ``endpoint`` it looked up and the ``stdout`` of
            ``getent ahostsv6 <endpoint>`` on the dialling host; a name whose
            first answer is no IPv6 address, or only the IPv4-mapped form
            ``getent`` synthesises for an A record, is left out.
    """
    resolved: dict[str, str] = {}
    for endpoint, answer in _first_answers(lookups):
        try:
            address = ipaddress.IPv6Address(answer)
        except ValueError:
            continue
        if address.ipv4_mapped is None:
            resolved[endpoint] = str(address)
    return resolved


def underlay_of(interface: Mapping[str, Any]) -> str:
    """The underlay an interface prefers, ``"ipv6"`` or ``""`` for IPv4 first.

    Args:
        interface: one entry of this role's ``networks.interfaces``, or one
            mesh declaration.
    """
    value = interface.get(UNDERLAY_KEY)
    if value is None or value == "":
        return ""
    if value != IPV6_UNDERLAY:
        raise ValueError(
            f"mesh '{interface.get('name')}' sets {UNDERLAY_KEY} to {value!r}; "
            f"only {IPV6_UNDERLAY!r} is accepted, or leave it out for IPv4 first"
        )
    return IPV6_UNDERLAY


def pins(
    meshes: Mapping[str, Mapping[str, Any]],
    ipv4: Mapping[str, str],
    ipv6: Mapping[str, str],
) -> dict[str, dict[str, str]]:
    """Mesh name to each dialled endpoint and the address its interface dials.

    Args:
        meshes: mesh name to this host's interface on it.
        ipv4: endpoint name to its IPv4 address, from ``underlay``.
        ipv6: endpoint name to its IPv6 address, from ``underlay_ipv6``;
            consulted first on a mesh whose underlay is ``"ipv6"``, otherwise
            only for a name without an IPv4 address. An endpoint neither
            resolves is left out.
    """
    pinned: dict[str, dict[str, str]] = {}
    for name, interface in sorted(meshes.items()):
        order = (ipv6, ipv4) if underlay_of(interface) else (ipv4, ipv6)
        pinned[str(name)] = {}
        for peer in dialled_peers(interface):
            endpoint = str(peer["endpoint"])
            for family in order:
                if endpoint in family:
                    pinned[str(name)][endpoint] = family[endpoint]
                    break
    return pinned


def unpinned(
    meshes: Mapping[str, Mapping[str, Any]], pinned: Mapping[str, Mapping[str, str]]
) -> list[str]:
    """The dialled endpoints that resolved to no address, sorted.

    Args:
        meshes: mesh name to this host's interface on it.
        pinned: the result of ``pins`` for the same meshes.
    """
    return sorted(
        {
            str(peer["endpoint"])
            for name, interface in meshes.items()
            for peer in dialled_peers(interface)
            if str(peer["endpoint"]) not in pinned.get(name, {})
        }
    )


def dialled_addresses(pinned: Mapping[str, Mapping[str, str]]) -> list[str]:
    """Every address this host dials, once each, ordered by mesh name.

    Args:
        pinned: the result of ``pins``.
    """
    return list(
        dict.fromkeys(
            address
            for _, addresses in sorted(pinned.items())
            for address in addresses.values()
        )
    )


def ipv6_addresses(addresses: Iterable[str]) -> list[str]:
    """The IPv6 literals among ``addresses``, in order.

    Args:
        addresses: IP literals of either family.
    """
    return [
        address
        for address in addresses
        if isinstance(ipaddress.ip_address(address), ipaddress.IPv6Address)
    ]


def pmtu_targets(
    meshes: Mapping[str, Mapping[str, Any]],
    pinned: Mapping[str, Mapping[str, str]],
    ipv4_resolvers: Iterable[str],
    ipv6_resolvers: Iterable[str],
) -> list[str]:
    """The addresses whose path MTU bounds this host's tunnels.

    Args:
        meshes: mesh name to this host's interface on it.
        pinned: the result of ``pins`` for the same meshes.
        ipv4_resolvers: public IPv4 addresses a host that dials nobody probes
            for a mesh whose underlay is IPv4.
        ipv6_resolvers: public IPv6 addresses it probes for a mesh whose
            underlay is ``"ipv6"``.
    """
    dialled = dialled_addresses(pinned)
    if dialled:
        return dialled
    underlays = {underlay_of(interface) for interface in meshes.values()}
    targets: list[str] = []
    if "" in underlays:
        targets += list(ipv4_resolvers)
    if IPV6_UNDERLAY in underlays:
        targets += list(ipv6_resolvers)
    return targets


def tunnel_overhead(targets: Iterable[str], ipv4_bytes: int, ipv6_bytes: int) -> int:
    """The bytes a tunnel packet adds on the path measured against ``targets``.

    Args:
        targets: the PMTU targets, from ``pmtu_targets``.
        ipv4_bytes: the overhead of WireGuard over IPv4.
        ipv6_bytes: the overhead of WireGuard over IPv6, taken as soon as
            one target is IPv6.
    """
    return int(ipv6_bytes) if ipv6_addresses(targets) else int(ipv4_bytes)


def endpoint_literal(address: str, port: int) -> str:
    """``address:port``, with an IPv6 address in brackets.

    Args:
        address: an IP literal of either family.
        port: the UDP port the peer listens on.
    """
    if ipv6_addresses([address]):
        return f"[{address}]:{int(port)}"
    return f"{address}:{int(port)}"


def awaited_peers(
    interface: Mapping[str, Any], swarm_manager: bool
) -> list[Mapping[str, Any]]:
    """The peers a deploy waits to have handshaked with on ``interface``.

    Args:
        interface: one entry of this role's ``networks.interfaces``.
        swarm_manager: whether the host is the swarm manager, which waits for
            none of its spokes.
    """
    if not interface.get("is_hub"):
        return _peers(interface)
    if swarm_manager:
        return []
    return [peer for peer in _peers(interface) if peer.get("endpoint")]


def awaited_keys(
    meshes: Mapping[str, Mapping[str, Any]], swarm_manager: bool
) -> dict[str, list[str]]:
    """Mesh name to the public keys its interface waits for, empty ones left out.

    Args:
        meshes: mesh name to this host's interface on it.
        swarm_manager: whether the host is the swarm manager.
    """
    awaited: dict[str, list[str]] = {}
    for name, interface in sorted(meshes.items()):
        keys = [
            str(peer["public_key"]) for peer in awaited_peers(interface, swarm_manager)
        ]
        if keys:
            awaited[str(name)] = keys
    return awaited


def handshaken(state: str, public_keys: Iterable[str]) -> bool:
    """Whether every key in ``public_keys`` holds a session WireGuard still accepts.

    Args:
        state: the host's ``date +%s`` on the first line, then the output of
            ``wg show <mesh> latest-handshakes`` from the same shell call.
        public_keys: the peers whose last handshake must lie within
            ``REJECT_AFTER_TIME`` seconds of that epoch.
    """
    lines = state.splitlines()
    if not lines or not lines[0].strip().isdecimal():
        return False
    now = int(lines[0])
    stamps: dict[str, int] = {}
    for line in lines[1:]:
        fields = line.split()
        if len(fields) == 2 and fields[1].isdecimal():
            stamps[fields[0]] = int(fields[1])
    return all(
        stamps.get(key, 0) > 0 and abs(now - stamps[key]) <= REJECT_AFTER_TIME
        for key in public_keys
    )


def primary_address(applications: Any, host: str) -> str:
    for entry in interfaces(applications):
        if entry.get("primary") and entry.get("host") == host:
            address = entry.get("address")
            if isinstance(address, str) and address:
                return address
    return ""
