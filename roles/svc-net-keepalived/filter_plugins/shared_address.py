from __future__ import annotations

import ipaddress

LOOPBACK = tuple(
    map(ipaddress.ip_network, ("127.0.0.0/8", "::1/128", "::ffff:127.0.0.0/104"))
)
WIDEST_PROXY_NETWORK = 8


def _is_ipv4(value: object) -> bool:
    try:
        ipaddress.IPv4Address(str(value))
    except ValueError:
        return False
    return True


def _is_router_id(value: object) -> bool:
    return str(value).isdecimal() and 1 <= int(value) <= 255


def _is_trustable(value: object) -> bool:
    text = str(value)
    try:
        network = ipaddress.ip_network(text)
    except ValueError:
        return False
    if "%" in text or text.partition("/")[2] not in ("", str(network.prefixlen)):
        return False
    return network.prefixlen >= WIDEST_PROXY_NETWORK and not any(
        network.version == own.version and network.overlaps(own) for own in LOOPBACK
    )


def _shape_problems(shared: object) -> list[str]:
    if not isinstance(shared, dict):
        return ["networks.shared is no mapping."]
    problems = [
        f"{name} is no list, an empty one is []."
        for name in ("members", "trusted_proxies")
        if not isinstance(shared.get(name), list)
    ]
    if not problems and not all(isinstance(m, dict) for m in shared["members"]):
        problems.append("members holds an entry without host, interface and address.")
    return problems


def _member_problems(member: dict, server: dict) -> list[str]:
    name, interface = member.get("host"), member.get("interface")
    address = member.get("address")
    problems = []
    if not name:
        problems.append("a member has no host.")
    if not _is_ipv4(address):
        problems.append(f"member {name} has no IPv4 address.")
    if not interface:
        problems.append(f"member {name} has no interface.")
    if name == server["name"]:
        if interface not in server["interfaces"]:
            problems.append(f"{name} has no interface '{interface}'.")
        if address not in server["addresses"]:
            problems.append(f"{name} does not have the address '{address}'.")
    return problems


def shared_address_problems(shared: object, server: dict) -> list[str]:
    """
    Args:
        shared: the role's ``networks.shared``.
        server: the ``name`` of the server in the inventory, its ``public``
            address from ``networks.internet.ip4``, and the ``interfaces`` and
            ``addresses`` it has.

    Returns:
        One sentence for each setting that does not fit.
    """
    shape = _shape_problems(shared)
    if shape:
        return shape
    address, router_id = shared.get("address"), shared.get("router_id")
    members, public = shared["members"], server["public"]
    hosts = [member.get("host") for member in members]
    names = set(map(str, hosts))
    own = [str(member.get("address")) for member in members]
    fits = {
        f"address '{address}' is no IPv4 address.": _is_ipv4(address),
        f"address '{address}' already belongs to a member.": address not in own,
        f"router_id '{router_id}' is not from 1 to 255.": _is_router_id(router_id),
        f"members does not name '{server['name']}' as text.": server["name"] in hosts,
        "members names a server twice.": len(names) == len(hosts),
        "members names an address twice.": len(set(own)) == len(own),
        f"networks.internet.ip4 is '{public}' instead of the address.": (
            len(members) == 1 or public == address
        ),
        **{
            f"trusted proxy '{proxy}' is no single address and no network from "
            f"/{WIDEST_PROXY_NETWORK} on, or it is loopback.": _is_trustable(proxy)
            for proxy in shared["trusted_proxies"]
        },
    }
    return [problem for problem, fit in fits.items() if not fit] + [
        problem for member in members for problem in _member_problems(member, server)
    ]


class FilterModule:
    def filters(self):
        return {"shared_address_problems": shared_address_problems}
