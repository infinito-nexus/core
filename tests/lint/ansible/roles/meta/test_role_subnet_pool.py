"""Lint: role networks are slots of the index pool.

A pool role network declares a stable ``index`` in its ``meta/networks.yml``;
its IPv4 subnet is slot ``index`` of ``NETWORK_ROLE_INDEX_POOL``. A literal
``subnet`` is allowed only next to ``local.outside_pool: true``, where
something outside this repository pins the block. ``NETWORK_ROLE_SUBNET_EXCEPTION_ROLES``
collects those roles through ``lookup('role_subnet_exceptions')`` rather
than listing them.
"""

from __future__ import annotations

import ipaddress
import unittest

from utils.cache.yaml import load_yaml_any
from utils.meta.scan import iter_outside_pool_roles, iter_role_dirs, iter_subnets
from utils.networks.plan import NETWORKS_FILE, role_index_pool
from utils.roles.mapping import ROLE_FILE_META_NETWORKS

_FIX = "Fix: declare the slot `infinito contributing network address suggest` names."


def _locals() -> dict[str, dict]:
    found = {}
    for role_dir in iter_role_dirs():
        data = load_yaml_any(
            str(role_dir / ROLE_FILE_META_NETWORKS), default_if_missing={}
        )
        local = data.get("local") if isinstance(data, dict) else None
        if isinstance(local, dict):
            found[role_dir.name] = local
    return found


def _networks_vars() -> dict:
    return load_yaml_any(str(NETWORKS_FILE), default_if_missing={}) or {}


class TestRoleSubnetPool(unittest.TestCase):
    def test_every_role_network_declares_an_index(self) -> None:
        missing = sorted(
            role for role, local in _locals().items() if "index" not in local
        )
        self.assertEqual(
            missing, [], f"These role networks declare no networks.local.index. {_FIX}"
        )

    def test_a_literal_subnet_needs_outside_pool(self) -> None:
        literal = sorted(
            f"- {role}: {local['subnet']}"
            for role, local in _locals().items()
            if "subnet" in local and local.get("outside_pool") is not True
        )
        if literal:
            self.fail(
                "These role networks declare a literal networks.local.subnet "
                "without networks.local.outside_pool: true:\n"
                + "\n".join(literal)
                + f"\n\n{_FIX} Keep a literal subnet only where something "
                "outside this repository pins it, and set outside_pool next to it."
            )

    def test_outside_pool_declares_its_subnet(self) -> None:
        bare = sorted(
            role
            for role, local in _locals().items()
            if local.get("outside_pool") is True and "subnet" not in local
        )
        self.assertEqual(
            bare, [], "outside_pool is set without the networks.local.subnet it pins"
        )

    def test_no_literal_resolver_address(self) -> None:
        literal = sorted(
            role for role, local in _locals().items() if "dns_resolver" in local
        )
        self.assertEqual(
            literal,
            [],
            "Declare networks.local.dns_resolver_host, the host number inside the "
            "role's subnet, instead of a literal dns_resolver address",
        )

    def test_every_role_subnet_sits_in_the_declared_space(self) -> None:
        declared = dict(iter_subnets())
        allowed = [ipaddress.ip_network(role_index_pool())] + [
            declared[role] for role in iter_outside_pool_roles() if role in declared
        ]
        outside = sorted(
            f"- {role}: {subnet}"
            for role, subnet in declared.items()
            if not any(subnet.subnet_of(block) for block in allowed)
        )
        self.assertEqual(outside, [], "Role subnets outside the declared space")

    def test_the_exceptions_are_collected_from_the_roles(self) -> None:
        self.assertEqual(
            _networks_vars().get("NETWORK_ROLE_SUBNET_EXCEPTION_ROLES"),
            "{{ lookup('role_subnet_exceptions') }}",
            f"{NETWORKS_FILE}: NETWORK_ROLE_SUBNET_EXCEPTION_ROLES must collect "
            "the roles that set networks.local.outside_pool, not list them",
        )

    def test_the_exceptions_are_not_already_covered(self) -> None:
        pool = ipaddress.ip_network(role_index_pool())
        declared = dict(iter_subnets())
        redundant = sorted(
            role
            for role in iter_outside_pool_roles()
            if role in declared and declared[role].subnet_of(pool)
        )
        self.assertEqual(
            redundant,
            [],
            f"outside_pool is set on role(s) whose subnet already sits inside {pool}; "
            "drop the flag and the literal subnet",
        )

    def test_no_role_network_overlaps_nested_docker(self) -> None:
        data = _networks_vars()
        nested = [
            ("NETWORK_NESTED_DOCKER_BIP", data["NETWORK_NESTED_DOCKER_BIP"]),
            *(
                ("NETWORK_NESTED_DOCKER_ADDRESS_POOLS", pool["base"])
                for pool in data["NETWORK_NESTED_DOCKER_ADDRESS_POOLS"]
            ),
        ]
        clashes = sorted(
            f"- {role} ({subnet}) overlaps {name} ({cidr})"
            for role, subnet in iter_subnets()
            for name, cidr in nested
            if subnet.overlaps(ipaddress.ip_network(cidr, strict=False))
        )
        self.assertEqual(clashes, [], "Role networks inside the nested Docker ranges")


if __name__ == "__main__":
    unittest.main()
