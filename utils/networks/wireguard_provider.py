from __future__ import annotations

import hashlib
import ipaddress
import re
from collections.abc import Mapping
from typing import Any

from utils.networks.wireguard_provider_check import PROTOCOLS, ProfileCheck

APPLICATION_ID = "svc-net-wireguard"
ROOT = "networks.provider"
CREDENTIALS = "secrets.credentials"
PRIVATE_KEY = "provider_private_key"
PRESHARED_KEY = "provider_preshared_key"

PROFILE_KEYS: tuple[str, ...] = (
    "enabled",
    "address",
    "public_key",
    "endpoint",
    "allowed_ips",
    "dns",
    "scope",
    "forwards",
    "lan_ports",
    "lan_egress",
    "mesh",
)
ENDPOINT_KEYS: tuple[str, ...] = ("host", "port")
SCOPE_KEYS: tuple[str, ...] = ("roles", "bridges")
BRIDGE_KEYS: tuple[str, ...] = ("name", "subnet")
FORWARD_KEYS: tuple[str, ...] = ("port", "protocol", "target", "target_port")
LAN_PORT_KEYS: tuple[str, ...] = ("port", "protocol")
LAN_EGRESS_KEYS: tuple[str, ...] = ("address", "port", "protocol")
MESH_KEYS: tuple[str, ...] = ("mesh", "host", "port", "protocol")
ALLOWLISTS: tuple[str, ...] = ("forwards", "lan_ports", "lan_egress")

UNCHECKED_ROLE = "was not checked for a provider scope"
BRIDGE_PREFIX = "wgs"
BRIDGE_DIGITS = 12
IFNAME_MAX = 15

_IFNAME = re.compile(r"^[A-Za-z0-9_.-]+$")


def bridge_name(role: str) -> str:
    """Args:
    role: a role id of ``scope.roles``.
    """
    digest = hashlib.sha256(role.encode()).hexdigest()
    return BRIDGE_PREFIX + digest[:BRIDGE_DIGITS]


def bridge_names(roles: list[str]) -> dict[str, str]:
    """Args:
        roles: the role ids of ``scope.roles``.

    Returns:
        Role id to its bridge name.

    Raises:
        ValueError: two roles get the same bridge name.
    """
    names: dict[str, str] = {}
    owners: dict[str, str] = {}
    for role in roles:
        name = bridge_name(role)
        if name in owners and owners[name] != role:
            raise ValueError(
                f"{ROOT}.scope.roles: {owners[name]!r} and {role!r} both get "
                f"the bridge name {name!r}; remove one of them from the scope"
            )
        owners[name] = role
        names[role] = name
    return names


def _networks(cidrs: Any) -> list[Any]:
    return [ipaddress.ip_network(str(cidr), strict=False) for cidr in cidrs]


def _inside(address: Any, networks: list[Any]) -> bool:
    return any(address.version == net.version and address in net for net in networks)


def _peers(interface: Any) -> list[Mapping[str, Any]]:
    listed = interface.get("peers") if isinstance(interface, Mapping) else None
    if not isinstance(listed, (list, tuple)):
        return []
    return [peer for peer in listed if isinstance(peer, Mapping)]


def peer_address(meshes: Mapping[str, Any], mesh: str, host: str) -> str:
    """Args:
        meshes: mesh name to this host's own interface on it.
        mesh: the mesh name.
        host: the inventory hostname of the peer.

    Returns:
        The address this host's own interface on *mesh* lists for *host*, or
        ``""`` when the host is no peer of that interface.
    """
    for peer in _peers(meshes.get(mesh)):
        address = peer.get("address")
        if peer.get("host") == host and isinstance(address, str) and address:
            return address
    return ""


def _scope_subnet(
    check: ProfileCheck, network: Any, path: str, mesh_pool: Any, internal: list[Any]
) -> None:
    if network.overlaps(mesh_pool):
        check.refuse(path, f"{network} overlaps the mesh pool {mesh_pool}")
    if not any(network.subnet_of(net) for net in internal if net.version == 4):
        check.refuse(path, f"{network} lies outside the internal ranges")


def violations(
    profile: Any,
    *,
    private_key: Any,
    preshared_key: Any,
    interface: str,
    meshes: Mapping[str, Any],
    role_subnets: Mapping[str, Any],
    role_refusals: Mapping[str, list[str]],
    mesh_pool: str,
    internal_cidrs: list[str],
    dns_port: int,
) -> list[str]:
    """Args:
    profile: ``networks.provider`` of svc-net-wireguard.
    private_key: the ``provider_private_key`` credential, empty when unset.
    preshared_key: the ``provider_preshared_key`` credential, empty when unset.
    interface: the provider interface name, ``WIREGUARD_PROVIDER_INTERFACE``.
    meshes: mesh name to this host's own interface on it.
    role_subnets: role id of ``scope.roles`` to its ``networks.local.subnet``.
    role_refusals: role id of ``scope.roles`` to every reason its own files
        keep it out of a scope, from
        ``utils.networks.wireguard_provider_roles.scope_role_refusals``; a
        role missing from it is refused as unchecked.
    mesh_pool: ``NETWORK_MESH_POOL``.
    internal_cidrs: ``NETWORK_INTERNAL_CIDRS``.
    dns_port: the DNS port the scope's resolvers answer on.
    """
    check = ProfileCheck()
    for name in sorted(meshes):
        if name == interface:
            check.refuse(
                f"networks.interfaces[{name}]",
                f"names a mesh like the provider interface {interface!r}; "
                "rename the mesh",
            )
    if not check.keys(profile, ROOT, PROFILE_KEYS):
        return check.found
    enabled = profile["enabled"]
    if not isinstance(enabled, bool):
        check.refuse(f"{ROOT}.enabled", f"must be true or false, got {enabled!r}")
    enabled = enabled is True

    check.key(private_key, f"{CREDENTIALS}.{PRIVATE_KEY}", required=enabled)
    check.key(preshared_key, f"{CREDENTIALS}.{PRESHARED_KEY}", required=False)
    check.key(profile["public_key"], f"{ROOT}.public_key", required=enabled)
    if enabled or profile["address"] not in ("", None):
        check.interface_address(profile["address"], f"{ROOT}.address")

    endpoint = profile["endpoint"]
    if check.keys(endpoint, f"{ROOT}.endpoint", ENDPOINT_KEYS):
        if enabled or endpoint["host"] not in ("", None):
            check.host(endpoint["host"], f"{ROOT}.endpoint.host")
        if enabled or endpoint["port"] != 0:
            check.port(endpoint["port"], f"{ROOT}.endpoint.port")

    allowed = [
        network
        for index, raw in enumerate(
            check.items(profile["allowed_ips"], f"{ROOT}.allowed_ips")
        )
        if (network := check.network(raw, f"{ROOT}.allowed_ips[{index}]")) is not None
    ]
    if enabled and not allowed:
        check.refuse(
            f"{ROOT}.allowed_ips", "is empty, so nothing routes into the tunnel"
        )
    dns = [
        (f"{ROOT}.dns[{index}]", address)
        for index, raw in enumerate(check.items(profile["dns"], f"{ROOT}.dns"))
        if (address := check.ipv4_address(raw, f"{ROOT}.dns[{index}]")) is not None
    ]
    for path, address in dns:
        if not _inside(address, allowed):
            check.refuse(
                path,
                f"{address} lies outside allowed_ips, so it would not go through the tunnel",
            )

    pool = ipaddress.ip_network(str(mesh_pool), strict=False)
    internal = _networks(internal_cidrs)
    scope_v4: list[Any] = []
    scope = profile["scope"]
    declared = False
    if check.keys(scope, f"{ROOT}.scope", SCOPE_KEYS):
        roles = check.items(scope["roles"], f"{ROOT}.scope.roles")
        bridges = check.entries(scope["bridges"], f"{ROOT}.scope.bridges", BRIDGE_KEYS)
        declared = bool(roles or bridges)
        valid_roles = []
        for index, role in enumerate(roles):
            path = f"{ROOT}.scope.roles[{index}]"
            if not isinstance(role, str) or not role.strip():
                check.refuse(path, f"must be a role id, got {role!r}")
                continue
            valid_roles.append(role)
            for reason in role_refusals.get(role, [UNCHECKED_ROLE]):
                check.refuse(path, f"{role!r} {reason}")
            subnet = role_subnets.get(role)
            if subnet in ("", None):
                check.refuse(path, f"{role!r} declares no networks.local.subnet")
                continue
            network = check.network(subnet, f"{path} ({role} networks.local.subnet)")
            if network is not None:
                _scope_subnet(check, network, path, pool, internal)
                scope_v4.append(network)
        try:
            names = bridge_names(valid_roles)
        except ValueError as exc:
            check.found.append(str(exc))
            names = {}
        for path, bridge in bridges:
            name = bridge["name"]
            if (
                not isinstance(name, str)
                or not _IFNAME.match(name)
                or len(name) > IFNAME_MAX
            ):
                check.refuse(
                    f"{path}.name",
                    f"must be an interface name of at most {IFNAME_MAX} characters "
                    f"from [A-Za-z0-9_.-], got {name!r}",
                )
            elif name in names.values():
                check.refuse(
                    f"{path}.name", f"{name!r} is the bridge name of a scoped role"
                )
            network = check.network(bridge["subnet"], f"{path}.subnet")
            if network is not None:
                _scope_subnet(check, network, f"{path}.subnet", pool, internal)
                scope_v4.append(network)

    if declared and not dns:
        check.refuse(
            f"{ROOT}.dns", "is empty, but the scope's DNS must go to the provider"
        )

    forwards = check.entries(profile["forwards"], f"{ROOT}.forwards", FORWARD_KEYS)
    lan_ports = check.entries(profile["lan_ports"], f"{ROOT}.lan_ports", LAN_PORT_KEYS)
    lan_egress = check.entries(
        profile["lan_egress"], f"{ROOT}.lan_egress", LAN_EGRESS_KEYS
    )
    mesh = check.entries(profile["mesh"], f"{ROOT}.mesh", MESH_KEYS)

    if not declared:
        for key, listed in zip(
            ALLOWLISTS, (forwards, lan_ports, lan_egress), strict=True
        ):
            if listed or profile[key]:
                check.refuse(
                    f"{ROOT}.{key}",
                    "needs a scope: scope.roles and scope.bridges are empty",
                )

    seen: dict[tuple[Any, Any], str] = {}
    for path, entry in forwards:
        port = check.port(entry["port"], f"{path}.port")
        protocol = check.protocol(entry["protocol"], f"{path}.protocol")
        check.port(entry["target_port"], f"{path}.target_port")
        target = check.ipv4_address(entry["target"], f"{path}.target")
        if target is not None and declared and not _inside(target, scope_v4):
            check.refuse(
                f"{path}.target",
                f"{target} lies outside the scope, so its replies would not return through the tunnel",
            )
        if port is not None and protocol is not None:
            if (port, protocol) in seen:
                check.refuse(
                    path,
                    f"forwards {protocol} port {port} again; {seen[(port, protocol)]} already does",
                )
            seen.setdefault((port, protocol), path)

    for path, entry in lan_ports:
        check.port(entry["port"], f"{path}.port")
        check.protocol(entry["protocol"], f"{path}.protocol")

    for path, entry in lan_egress:
        port = check.port(entry["port"], f"{path}.port")
        check.protocol(entry["protocol"], f"{path}.protocol")
        if port == dns_port:
            check.refuse(
                f"{path}.port",
                f"is the DNS port {dns_port}; the scope's DNS always goes to the provider",
            )
        address = check.ipv4_address(entry["address"], f"{path}.address")
        if address is None:
            continue
        if not _inside(address, internal):
            check.refuse(
                f"{path}.address", f"{address} lies outside the internal ranges"
            )
        if _inside(address, scope_v4):
            check.refuse(f"{path}.address", f"{address} lies inside the scope")
        if address in pool:
            check.refuse(
                f"{path}.address", f"{address} lies inside the mesh pool {pool}"
            )

    for path, entry in mesh:
        check.port(entry["port"], f"{path}.port")
        check.protocol(entry["protocol"], f"{path}.protocol")
        name = entry["mesh"]
        if name not in meshes:
            check.refuse(
                f"{path}.mesh",
                f"{name!r} is no mesh of this host; known: {', '.join(sorted(meshes)) or 'none'}",
            )
            continue
        if not peer_address(meshes, name, entry["host"]):
            check.refuse(
                f"{path}.host", f"{entry['host']!r} is no peer of this host on {name!r}"
            )
    return check.found


def _element(*parts: Any) -> str:
    return " . ".join(str(part) for part in parts)


def plan(
    profile: Mapping[str, Any],
    *,
    meshes: Mapping[str, Any],
    role_subnets: Mapping[str, Any],
    local_v4: list[str],
) -> dict[str, Any]:
    """Args:
        profile: ``networks.provider``, already free of violations.
        meshes: mesh name to this host's own interface on it.
        role_subnets: role id of ``scope.roles`` to its ``networks.local.subnet``.
        local_v4: the destinations a reply of the scope may return to.

    Returns:
        ``enabled``; ``scope_v4``, the scope's subnets; ``scope_ifaces``, the
        bridge names of the scope; ``bridges``, role id to bridge name;
        ``dns``; ``local_v4``; ``forwards``, the DNAT entries;
        ``forward_elements``, ``lan_egress`` and ``lan_ports`` (per protocol),
        the set elements; ``mesh``, one rule per mesh entry with its
        ``interface`` and ``address``; ``mesh_ifaces``, the listed meshes;
        ``mesh_names``, every mesh of this host. Everything but
        ``mesh_names`` is empty for a disabled profile.
    """
    enabled = profile.get("enabled") is True
    roles = list(profile["scope"]["roles"]) if enabled else []
    bridges = list(profile["scope"]["bridges"]) if enabled else []
    names = bridge_names(roles)
    subnets = {ipaddress.ip_network(str(role_subnets[role])) for role in roles}
    subnets |= {ipaddress.ip_network(str(bridge["subnet"])) for bridge in bridges}
    scope_v4 = [str(network) for network in sorted(subnets)]
    scoped = bool(scope_v4)

    def listed(key: str) -> list[Mapping[str, Any]]:
        return list(profile[key]) if scoped else []

    forwards = [
        {
            "port": int(entry["port"]),
            "protocol": str(entry["protocol"]),
            "target": str(entry["target"]),
            "target_port": int(entry["target_port"]),
        }
        for entry in listed("forwards")
    ]
    mesh = [
        {
            "interface": str(entry["mesh"]),
            "address": peer_address(meshes, str(entry["mesh"]), str(entry["host"])),
            "protocol": str(entry["protocol"]),
            "port": int(entry["port"]),
        }
        for entry in listed("mesh")
    ]
    return {
        "enabled": enabled,
        "scope_v4": scope_v4,
        "scope_ifaces": sorted(set(names.values()) | {str(b["name"]) for b in bridges}),
        "bridges": names,
        "dns": [str(address) for address in profile["dns"]] if enabled else [],
        "local_v4": list(local_v4) if scoped else [],
        "forwards": forwards,
        "forward_elements": sorted(
            {_element(f["target"], f["protocol"], f["target_port"]) for f in forwards}
        ),
        "lan_egress": sorted(
            {
                _element(e["address"], e["protocol"], int(e["port"]))
                for e in listed("lan_egress")
            }
        ),
        "lan_ports": {
            protocol: sorted(
                {
                    int(e["port"])
                    for e in listed("lan_ports")
                    if e["protocol"] == protocol
                }
            )
            for protocol in PROTOCOLS
        },
        "mesh": mesh,
        "mesh_ifaces": sorted({rule["interface"] for rule in mesh}),
        "mesh_names": sorted(str(name) for name in meshes),
    }


NO_CONTRACT: dict[str, Any] = {"dns": [], "bridge": ""}


def container_contract(
    applications: Any, group_names: Any, role: Any
) -> dict[str, Any]:
    """Args:
        applications: the merged applications mapping.
        group_names: the groups of the host the role renders on.
        role: the role id whose compose file renders.

    Returns:
        ``{"dns", "bridge"}``: the provider's ``dns`` and the role's bridge
        name for a role of ``scope.roles`` on an enabled provider host, empty
        values off the provider group, with the provider disabled and for a
        role outside ``scope.roles``.

    Raises:
        ValueError: on a provider host whose block cannot tell whether the
            role is scoped, or whose ``dns`` or bridge names do not hold for a
            scoped role.
        TypeError: on a provider host whose ``scope.roles`` is no list.
    """
    if APPLICATION_ID not in list(group_names or []):
        return dict(NO_CONTRACT)
    try:
        profile = applications[APPLICATION_ID]["networks"]["provider"]
        enabled = profile["enabled"]
        roles = profile["scope"]["roles"] if enabled is True else []
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError(
            f"{ROOT} is malformed ({type(exc).__name__}), so no role on this "
            "host can tell whether it is scoped"
        ) from exc
    if enabled is not True and enabled is not False:
        raise ValueError(f"{ROOT}.enabled must be true or false")
    if not isinstance(roles, list):
        raise TypeError(f"{ROOT}.scope.roles must be a list")
    if role not in roles:
        return dict(NO_CONTRACT)
    dns = profile.get("dns")
    if not isinstance(dns, list) or not dns:
        raise ValueError(f"{ROOT}.dns must list the resolvers of scoped {role!r}")
    try:
        resolvers = [str(ipaddress.IPv4Address(str(address))) for address in dns]
    except ValueError as exc:
        raise ValueError(f"{ROOT}.dns must hold IPv4 addresses only") from exc
    names = bridge_names([str(entry) for entry in roles])
    return {"dns": resolvers, "bridge": names[str(role)]}
