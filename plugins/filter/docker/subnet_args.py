"""Filter ``docker_subnet_args``: the ``container network create`` subnet flags.

    argv: "{{ [...] + (lookup('role_subnets', network_role_id) | docker_subnet_args) + [...] }}"

Args:
    subnets: what ``lookup('role_subnets', <one role>)`` returns, the IPv4
        subnet first and at most one IPv6 /64 after it.

Returns:
    ``--subnet`` per subnet, preceded by ``--ipv6`` when an IPv6 subnet is
    among them.
"""

from __future__ import annotations

import ipaddress

from ansible.errors import AnsibleFilterError


def docker_subnet_args(subnets: list[str]) -> list[str]:
    try:
        networks = [ipaddress.ip_network(str(subnet)) for subnet in subnets or []]
    except ValueError as exc:
        raise AnsibleFilterError(f"docker_subnet_args: {exc}") from exc
    versions = [network.version for network in networks]
    if versions not in ([4], [4, 6]):
        raise AnsibleFilterError(
            "docker_subnet_args: expected one IPv4 subnet and at most one IPv6 "
            f"subnet after it, got {list(subnets or [])!r}"
        )
    args = ["--ipv6"] if 6 in versions else []
    for network in networks:
        args += ["--subnet", str(network)]
    return args


class FilterModule:
    def filters(self):
        return {"docker_subnet_args": docker_subnet_args}
