from __future__ import annotations

import os
import re
import unittest
import unittest.mock as mock
from ipaddress import ip_address, ip_network

from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from plugins.lookup import access_sources
from utils import PROJECT_ROOT
from utils.access.sources import builtin_sources
from utils.cache.files import iter_project_files_with_content
from utils.cache.yaml import load_yaml_any

NETWORKS = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/08_networks.yml"))
MESH = ["10.100.0.0/16"]
ROLE_SUBNETS = {"web-app-a": "192.168.101.0/28", "web-app-b": "192.168.102.0/28"}
OVERLAYS = ["10.0.1.0/24", "172.18.0.0/16"]
BRIDGE = "10.208.0.1"
HOST_ADDRESS = "203.0.113.20"
WIDE = "0.0.0.0/0"
APP_SUBNET = "192.168.250.0/28"
APP_LIVE = "10.99.0.0/16"
HOSTVARS = {
    "stack": {
        "ansible_facts": {
            "docker0": {"ipv4": {"address": BRIDGE}},
            "default_ipv4": {"address": HOST_ADDRESS},
        }
    }
}


def backend_host(swarm: bool) -> str:
    """
    Args:
        swarm: whether the facts describe a swarm deploy.

    Returns:
        ``NETWORK_TOR_HS_BACKEND_HOST`` evaluated for the stack host.
    """
    environment = NativeEnvironment(undefined=StrictUndefined)
    return environment.from_string(NETWORKS["NETWORK_TOR_HS_BACKEND_HOST"]).render(
        hostvars=HOSTVARS,
        STACK_HOST="stack",
        IS_SWARM_MODE=swarm,
        NETWORK_LOOPBACK_IPV4=NETWORKS["NETWORK_LOOPBACK_IPV4"],
    )


def definitions(name: str) -> list[str]:
    """
    Args:
        name: a variable name.

    Returns:
        ``path:line`` of every YAML key and Jinja ``set`` outside ``tests/``
        that defines *name*, the path relative to the project root.
    """
    pattern = re.compile(
        rf"^[ \t]*(?:-[ \t]+)?[\"']?{name}[\"']?[ \t]*:(?!\S)"
        rf"|\{{%-?\s*set\s+{name}\s*=",
        re.MULTILINE,
    )
    root = str(PROJECT_ROOT) + os.sep
    found = []
    for path, content in iter_project_files_with_content(
        extensions=(".yml", ".yaml", ".j2"), exclude_tests=True
    ):
        if name not in content:
            continue
        for match in pattern.finditer(content):
            line = content.count("\n", 0, match.start()) + 1
            found.append(f"{path.removeprefix(root)}:{line}")
    return found


def lookup_sources(
    swarm: bool, tor: bool, split: bool = False, play_view: bool = False
) -> dict[str, list[str]]:
    """
    Args:
        swarm: whether the play runs in swarm mode.
        tor: whether ``svc-net-tor`` is deployed.
        split: whether the play runs on an app host that widens its own
            network variables, its applications view and its live subnets,
            while the edge host ``edge-1`` holds the shipped ones.
        play_view: whether the applications lookup answers with the app
            host's view whatever variables it gets.

    Returns:
        The result of ``lookup('access_sources')`` for that play.
    """
    applications = {
        role: {"networks": {"local": {"subnet": subnet}}}
        for role, subnet in ROLE_SUBNETS.items()
    }
    applications["web-app-elsewhere"] = {
        "networks": {"local": {"subnet": "192.168.200.0/28"}}
    }
    app_view = {
        **applications,
        "web-app-a": {"networks": {"local": {"subnet": APP_SUBNET}}},
    }

    def view(_terms, variables=None, **_kwargs):
        on_app = (variables or {}).get("inventory_hostname") == "app-1"
        return [app_view if play_view or on_app else applications]

    def get(name, **_kwargs):
        plugin = mock.Mock()
        if name == "applications":
            plugin.run.side_effect = view
        else:
            plugin.run.return_value = [MESH]
        return plugin

    variables = {
        "NETWORK_PRIVATE_CIDRS": NETWORKS["NETWORK_PRIVATE_CIDRS"],
        "NETWORK_DOCKER_ADDRESS_POOLS": NETWORKS["NETWORK_DOCKER_ADDRESS_POOLS"],
        "ACCESS_DOCKER_LIVE_SUBNETS": OVERLAYS if swarm else [],
        "ACCESS_SOURCES": {},
        "NETWORK_TOR_HS_BACKEND_HOST": backend_host(swarm),
        "group_names": list(ROLE_SUBNETS),
        "groups": {"svc-net-tor": ["stack"]} if tor else {},
    }
    if split:
        variables = {
            **variables,
            "inventory_hostname": "app-1",
            "ACCESS_EDGE_HOST": "edge-1",
            "NETWORK_PRIVATE_CIDRS": {"wide": WIDE},
            "ACCESS_DOCKER_LIVE_SUBNETS": [APP_LIVE],
            "group_names": ["web-app-elsewhere"],
            "hostvars": {"edge-1": dict(variables)},
        }
    lookup = access_sources.LookupModule()
    lookup._templar = None
    lookup._loader = None
    with mock.patch.object(access_sources.lookup_loader, "get", side_effect=get):
        return lookup.run([], variables=variables)[0]


def covers(cidrs: list[str], address: str) -> bool:
    target = ip_address(address)
    return any(
        target.version == ip_network(cidr).version and target in ip_network(cidr)
        for cidr in cidrs
    )


def whole_pools() -> list[str]:
    return [
        NETWORKS["NETWORK_PRIVATE_CIDRS"]["class_c"],
        NETWORKS["NETWORK_PRIVATE_CIDRS"]["class_b"],
        *(pool["base"] for pool in NETWORKS["NETWORK_DOCKER_ADDRESS_POOLS"]),
    ]


def docker_holds_only_allocated(docker: list[str]) -> bool:
    """
    Args:
        docker: the CIDRs of the ``docker`` source.

    Returns:
        Whether ``docker`` names no whole pool.
    """
    return not set(whole_pools()) & set(docker)


class TestTorBackendHost(unittest.TestCase):
    def test_compose_dials_the_bridge_and_swarm_the_host_address(self) -> None:
        self.assertEqual(backend_host(swarm=False), BRIDGE)
        self.assertEqual(backend_host(swarm=True), HOST_ADDRESS)

    def test_the_tor_backend_host_has_one_definition(self) -> None:
        found = definitions("NETWORK_TOR_HS_BACKEND_HOST")
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("group_vars/"), found)
        self.assertEqual(definitions("TOR_HS_BACKEND_HOST"), [])


class TestBuiltinSources(unittest.TestCase):
    def test_any_is_every_address(self) -> None:
        sources = lookup_sources(swarm=False, tor=False)
        for address in ("203.0.113.7", "10.208.0.1", "2001:db8::1", "127.0.0.1"):
            self.assertTrue(covers(sources["any"], address), address)

    def test_mesh_is_the_mesh_ranges(self) -> None:
        self.assertEqual(lookup_sources(swarm=False, tor=False)["mesh"], MESH)

    def test_lan_is_the_three_private_blocks(self) -> None:
        lan = lookup_sources(swarm=True, tor=False)["lan"]
        self.assertEqual(
            sorted(lan), sorted(NETWORKS["NETWORK_PRIVATE_CIDRS"].values())
        )

    def test_docker_holds_only_allocated_subnets(self) -> None:
        for swarm in (False, True):
            docker = lookup_sources(swarm=swarm, tor=False)["docker"]
            self.assertTrue(docker_holds_only_allocated(docker), docker)
            self.assertTrue(set(ROLE_SUBNETS.values()) <= set(docker))
            self.assertTrue(covers(docker, BRIDGE))
            self.assertFalse(covers(docker, "192.168.200.1"))
            self.assertFalse(covers(docker, "192.168.1.20"))
            self.assertEqual(set(OVERLAYS) <= set(docker), swarm)

    def test_the_docker_check_catches_a_whole_pool(self) -> None:
        pool = NETWORKS["NETWORK_PRIVATE_CIDRS"]["class_c"]
        broken = builtin_sources(
            mesh_ranges=MESH,
            private_cidrs=NETWORKS["NETWORK_PRIVATE_CIDRS"],
            role_subnets=[pool],
            docker_address_pools=NETWORKS["NETWORK_DOCKER_ADDRESS_POOLS"],
            live_subnets=[],
        )["docker"]
        self.assertFalse(docker_holds_only_allocated(broken))

    def test_an_app_host_derives_the_sources_from_the_edge_host(self) -> None:
        split = lookup_sources(swarm=False, tor=False, split=True)
        self.assertNotIn(WIDE, split["lan"])
        self.assertTrue(set(ROLE_SUBNETS.values()) <= set(split["docker"]))
        self.assertFalse(covers(split["docker"], "192.168.200.1"))

    def test_the_edge_check_catches_a_play_host_derivation(self) -> None:
        own = lookup_sources(swarm=False, tor=False, split=True)
        with mock.patch.object(
            access_sources,
            "edge_variables",
            side_effect=lambda variables, _t: variables,
        ):
            widened = lookup_sources(swarm=False, tor=False, split=True)
        self.assertIn(WIDE, widened["lan"])
        self.assertNotEqual(own["lan"], widened["lan"])
        self.assertIn(APP_LIVE, widened["docker"])

    def test_an_app_host_subnet_never_widens_docker_on_the_edge(self) -> None:
        split = lookup_sources(swarm=True, tor=False, split=True)
        self.assertFalse(covers(split["docker"], "192.168.250.1"))
        self.assertNotIn(APP_LIVE, split["docker"])
        self.assertTrue(covers(split["docker"], "192.168.101.1"))

    def test_the_subnet_check_catches_the_play_host_applications(self) -> None:
        widened = lookup_sources(swarm=True, tor=False, split=True, play_view=True)
        self.assertTrue(covers(widened["docker"], "192.168.250.1"))

    def test_tor_holds_no_address_in_any_mode(self) -> None:
        for swarm in (False, True):
            for tor in (False, True):
                with self.subTest(swarm=swarm, tor=tor):
                    self.assertEqual(lookup_sources(swarm=swarm, tor=tor)["tor"], [])


if __name__ == "__main__":
    unittest.main()
