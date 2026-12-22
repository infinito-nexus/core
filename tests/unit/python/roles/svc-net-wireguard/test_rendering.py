from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path
from typing import Any, ClassVar

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = Path(PROJECT_ROOT) / "roles" / "svc-net-wireguard"

HUB_PEER = {
    "host": "galaxy",
    "endpoint": "vpn.example.org",
    "public_key": "key-galaxy",
    "address": "10.0.0.1",
    "allowed_ips": "10.0.0.0/24",
    "is_hub": True,
}
FIXED_SPOKE = {
    "host": "echo-srv",
    "endpoint": "echo-srv",
    "public_key": "key-echo",
    "address": "10.0.0.11",
    "allowed_ips": "10.0.0.11/32",
    "is_hub": False,
}
ROAMING_SPOKE = {
    "host": "laptop",
    "public_key": "key-laptop",
    "address": "10.0.0.5",
    "allowed_ips": "10.0.0.5/32",
    "is_hub": False,
}

HUB = {
    "name": "wg0",
    "host": "galaxy",
    "address": "10.0.0.1",
    "subnet": "10.0.0.0/24",
    "listen_port": 51871,
    "is_hub": True,
    "peers": [FIXED_SPOKE, ROAMING_SPOKE],
}
ROAMER = {
    "name": "wg0",
    "host": "laptop",
    "address": "10.0.0.5",
    "subnet": "10.0.0.0/24",
    "listen_port": 51871,
    "is_hub": False,
    "peers": [HUB_PEER],
}
FULL_MEMBER = {
    "name": "alpha",
    "host": "host-1",
    "address": "10.100.200.11",
    "subnet": "10.100.200.0/24",
    "listen_port": 51900,
    "is_hub": False,
    "peers": [
        {**FIXED_SPOKE, "host": "host-2", "endpoint": "host-2", "public_key": "k2"},
        {**FIXED_SPOKE, "host": "host-3", "endpoint": "host-3", "public_key": "k3"},
    ],
}


PINS = {
    "wg0": {"vpn.example.org": "192.0.2.1"},
    "alpha": {"host-2": "192.0.2.12", "host-3": "192.0.2.13"},
}
IPV6_PINS = {
    "wg0": {"vpn.example.org": "2001:db8::1"},
    "alpha": {"host-2": "2001:db8::12", "host-3": "2001:db8::13"},
}
IPV6_ROAMER = {**ROAMER, "underlay": "ipv6"}
IPV6_FULL_MEMBER = {**FULL_MEMBER, "underlay": "ipv6"}

HUB_CONF = """[Interface]
Address = 10.0.0.1/24
PrivateKey = private-key-stub
MTU = 1360

ListenPort = 51871




[Peer]
PublicKey = key-echo
AllowedIPs = 10.0.0.11/32



[Peer]
PublicKey = key-laptop
AllowedIPs = 10.0.0.5/32



"""
ROAMER_CONF = """[Interface]
Address = 10.0.0.5/24
PrivateKey = private-key-stub
MTU = 1360




[Peer]
PublicKey = key-galaxy
AllowedIPs = 10.0.0.0/24

Endpoint = 192.0.2.1:51871
PersistentKeepalive = 25



"""
FULL_MEMBER_CONF = """[Interface]
Address = 10.100.200.11/24
PrivateKey = private-key-stub
MTU = 1360

ListenPort = 51900




[Peer]
PublicKey = k2
AllowedIPs = 10.0.0.11/32

Endpoint = 192.0.2.12:51900
PersistentKeepalive = 25



[Peer]
PublicKey = k3
AllowedIPs = 10.0.0.11/32

Endpoint = 192.0.2.13:51900
PersistentKeepalive = 25



"""


def _filters() -> dict:
    spec = importlib.util.spec_from_file_location(
        "mesh_peers_plugin", ROLE / "filter_plugins" / "mesh_peers.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.FilterModule().filters()


def _as_bool(value: Any) -> bool:
    return str(value).strip().lower() in ("true", "1", "yes")


def render_interface(mesh: dict, pins: dict, **extra: Any) -> str:
    """The wg-quick file the role renders for one interface.

    Args:
        mesh: one entry of ``networks.interfaces``.
        pins: mesh name to each dialled endpoint and the address it dials.
        extra: further role variables in scope while the template renders.
    """
    env = Environment(
        loader=FileSystemLoader(str(ROLE / "templates")),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
        keep_trailing_newline=True,
    )
    env.filters.update(_filters())
    return env.get_template("wg.conf.j2").render(
        mesh=mesh,
        WIREGUARD_PRIVATE_KEY="private-key-stub",
        wireguard_mtu=1360,
        wireguard_pins=pins,
        **extra,
    )


def _peer_blocks(rendered: str) -> dict[str, str]:
    blocks = rendered.split("[Peer]")[1:]
    return {
        next(
            line.split("=", 1)[1].strip()
            for line in block.splitlines()
            if line.startswith("PublicKey")
        ): block
        for block in blocks
    }


class TestTheComposeHub(unittest.TestCase):
    def setUp(self):
        self.rendered = render_interface(HUB, PINS)

    def test_it_listens_on_the_chosen_port(self):
        self.assertIn("ListenPort = 51871", self.rendered)

    def test_it_dials_no_spoke(self):
        self.assertNotIn("Endpoint", self.rendered)
        self.assertNotIn("PersistentKeepalive", self.rendered)

    def test_it_pins_every_spoke_to_its_own_address(self):
        peers = _peer_blocks(self.rendered)
        self.assertIn("AllowedIPs = 10.0.0.11/32", peers["key-echo"])
        self.assertIn("AllowedIPs = 10.0.0.5/32", peers["key-laptop"])


class TestTheRoamingSpoke(unittest.TestCase):
    def setUp(self):
        self.rendered = render_interface(ROAMER, PINS)

    def test_it_does_not_listen(self):
        self.assertNotIn("ListenPort", self.rendered)

    def test_it_dials_the_hub_at_its_resolved_ipv4_address(self):
        self.assertIn("Endpoint = 192.0.2.1:51871", self.rendered)

    def test_it_keeps_the_path_open_from_behind_nat(self):
        self.assertIn("PersistentKeepalive = 25", self.rendered)

    def test_it_routes_the_whole_subnet_through_the_hub(self):
        self.assertIn("AllowedIPs = 10.0.0.0/24", self.rendered)


class TestTheFullMeshMember(unittest.TestCase):
    def setUp(self):
        self.rendered = render_interface(FULL_MEMBER, PINS)

    def test_it_listens(self):
        self.assertIn("ListenPort = 51900", self.rendered)

    def test_it_dials_every_peer(self):
        peers = _peer_blocks(self.rendered)
        self.assertIn("Endpoint = 192.0.2.12:51900", peers["k2"])
        self.assertIn("Endpoint = 192.0.2.13:51900", peers["k3"])


class TestAnUnmarkedMeshRendersByteForByteAsBefore(unittest.TestCase):
    def test_the_hub(self):
        self.assertEqual(HUB_CONF, render_interface(HUB, PINS))

    def test_the_roaming_spoke(self):
        self.assertEqual(ROAMER_CONF, render_interface(ROAMER, PINS))

    def test_the_full_mesh_member(self):
        self.assertEqual(FULL_MEMBER_CONF, render_interface(FULL_MEMBER, PINS))


class TestTheIpv6Underlay(unittest.TestCase):
    def test_a_roaming_spoke_dials_the_hub_at_its_bracketed_ipv6_address(self):
        rendered = render_interface(IPV6_ROAMER, IPV6_PINS)
        self.assertIn("Endpoint = [2001:db8::1]:51871", rendered)
        self.assertIn("PersistentKeepalive = 25", rendered)

    def test_a_full_mesh_member_dials_every_peer_over_ipv6(self):
        peers = _peer_blocks(render_interface(IPV6_FULL_MEMBER, IPV6_PINS))
        self.assertIn("Endpoint = [2001:db8::12]:51900", peers["k2"])
        self.assertIn("Endpoint = [2001:db8::13]:51900", peers["k3"])

    def test_the_tunnel_inside_stays_ipv4(self):
        rendered = render_interface(IPV6_ROAMER, IPV6_PINS)
        self.assertIn("Address = 10.0.0.5/24", rendered)
        self.assertIn("AllowedIPs = 10.0.0.0/24", rendered)

    def test_the_hub_renders_the_same_either_way(self):
        self.assertEqual(render_interface(HUB, PINS), render_interface(HUB, IPV6_PINS))


class TestTheMtuWiring(unittest.TestCase):
    VARS: ClassVar[dict]
    V4_RESOLVERS: ClassVar[list] = ["198.51.100.1"]
    V6_RESOLVERS: ClassVar[list] = ["2001:db8:53::1"]

    @classmethod
    def setUpClass(cls):
        cls.VARS = load_yaml(ROLE / ROLE_FILE_VARS_MAIN)

    def _render(self, name: str, **context) -> Any:
        env = NativeEnvironment(undefined=StrictUndefined)
        env.filters.update(_filters())
        return env.from_string(self.VARS[name]).render(**context)

    def _overhead(
        self, meshes: dict, pins: dict, provider: list | None = None
    ) -> tuple[list, int]:
        targets = self._render(
            "WIREGUARD_PMTU_TARGETS",
            WIREGUARD_ACTIVE_MESHES=meshes,
            wireguard_pins=pins,
            WIREGUARD_PROVIDER_DIALLED_IPV4=provider or [],
            NETWORK_PUBLIC_DNS_RESOLVERS=self.V4_RESOLVERS,
            WIREGUARD_PMTU_RESOLVERS_IPV6=self.V6_RESOLVERS,
        )
        overhead = self._render(
            "WIREGUARD_TUNNEL_HEADER_BYTES",
            WIREGUARD_PMTU_TARGETS=targets,
            WIREGUARD_HEADER_BYTES_IPV4=self.VARS["WIREGUARD_HEADER_BYTES_IPV4"],
            WIREGUARD_HEADER_BYTES_IPV6=self.VARS["WIREGUARD_HEADER_BYTES_IPV6"],
        )
        return targets, overhead

    def test_an_ipv4_spoke_measures_its_hub_and_subtracts_60(self):
        self.assertEqual(
            (["192.0.2.1"], 60), self._overhead({"wg0": ROAMER}, {"wg0": PINS["wg0"]})
        )

    def test_an_ipv6_spoke_measures_its_hub_and_subtracts_80(self):
        self.assertEqual(
            (["2001:db8::1"], 80),
            self._overhead({"wg0": IPV6_ROAMER}, {"wg0": IPV6_PINS["wg0"]}),
        )

    def test_a_spoke_of_an_ipv4_mesh_that_hubs_an_ipv6_mesh_subtracts_80(self):
        meshes = {"wg0": ROAMER, "v6": {**HUB, "name": "v6", "underlay": "ipv6"}}
        self.assertEqual(
            ([*self.V6_RESOLVERS, "192.0.2.1"], 80),
            self._overhead(meshes, {"wg0": PINS["wg0"], "v6": {}}),
        )

    def test_an_ipv4_spoke_that_hubs_another_ipv4_mesh_measures_only_its_hub(self):
        meshes = {"wg0": ROAMER, "v4": {**HUB, "name": "v4"}}
        self.assertEqual(
            (["192.0.2.1"], 60),
            self._overhead(meshes, {"wg0": PINS["wg0"], "v4": {}}),
        )

    def test_the_provider_endpoint_joins_the_spoke_targets(self):
        self.assertEqual(
            (["192.0.2.1", "198.51.100.10"], 60),
            self._overhead({"wg0": ROAMER}, {"wg0": PINS["wg0"]}, ["198.51.100.10"]),
        )

    def test_a_provider_only_host_measures_the_provider_endpoint(self):
        self.assertEqual(
            (["198.51.100.10"], 60), self._overhead({}, {}, ["198.51.100.10"])
        )

    def test_a_host_without_targets_falls_back_to_the_ipv4_resolvers(self):
        self.assertEqual((self.V4_RESOLVERS, 60), self._overhead({}, {}))

    def _endpoints(self, name: str, meshes: dict) -> list:
        return self._render(name, WIREGUARD_ACTIVE_MESHES=meshes)

    def test_an_ipv4_only_host_looks_up_no_endpoint_over_ipv6(self):
        meshes = {"wg0": ROAMER, "alpha": FULL_MEMBER}
        self.assertEqual(
            ["host-2", "host-3", "vpn.example.org"],
            self._endpoints("WIREGUARD_DIALLED_ENDPOINTS_IPV4", meshes),
        )
        self.assertEqual(
            [], self._endpoints("WIREGUARD_DIALLED_ENDPOINTS_IPV6", meshes)
        )

    def test_a_marked_mesh_looks_its_endpoints_up_over_ipv6_only(self):
        meshes = {"wg0": IPV6_ROAMER, "alpha": FULL_MEMBER}
        self.assertEqual(
            ["host-2", "host-3"],
            self._endpoints("WIREGUARD_DIALLED_ENDPOINTS_IPV4", meshes),
        )
        self.assertEqual(
            ["vpn.example.org"],
            self._endpoints("WIREGUARD_DIALLED_ENDPOINTS_IPV6", meshes),
        )

    def test_the_provider_host_is_looked_up_over_ipv4_once(self):
        meshes = {"wg0": IPV6_ROAMER, "alpha": FULL_MEMBER}
        self.assertEqual(
            ["host-2", "host-3", "vpn.provider.example"],
            self._render(
                "WIREGUARD_RESOLVED_ENDPOINTS_IPV4",
                WIREGUARD_DIALLED_ENDPOINTS_IPV4=self._endpoints(
                    "WIREGUARD_DIALLED_ENDPOINTS_IPV4", meshes
                ),
                WIREGUARD_PROVIDER_ENDPOINTS=["vpn.provider.example", "host-2"],
            ),
        )

    def test_an_ipv4_hub_measures_the_ipv4_resolvers_and_subtracts_60(self):
        self.assertEqual(
            (self.V4_RESOLVERS, 60), self._overhead({"wg0": HUB}, {"wg0": {}})
        )

    def test_the_hub_of_an_ipv6_mesh_measures_the_ipv6_resolvers_and_subtracts_80(
        self,
    ):
        self.assertEqual(
            (self.V6_RESOLVERS, 80),
            self._overhead({"wg0": {**HUB, "underlay": "ipv6"}}, {"wg0": {}}),
        )

    def test_only_dialled_ipv6_addresses_need_a_route_check(self):
        pins = {"alpha": IPV6_PINS["alpha"], "wg0": PINS["wg0"]}
        self.assertEqual(
            ["2001:db8::12", "2001:db8::13"],
            self._render("WIREGUARD_DIALLED_IPV6", wireguard_pins=pins),
        )


class TestTheGateWiring(unittest.TestCase):
    VARS: ClassVar[dict]

    @classmethod
    def setUpClass(cls):
        cls.VARS = load_yaml(ROLE / ROLE_FILE_VARS_MAIN)

    def _awaited(self, groups: list[str], meshes: dict) -> dict:
        env = NativeEnvironment(undefined=StrictUndefined)
        env.filters.update(_filters())
        env.filters["bool"] = _as_bool
        manager = env.from_string(self.VARS["WIREGUARD_SWARM_MANAGER"]).render(
            group_names=groups
        )
        return env.from_string(self.VARS["WIREGUARD_AWAITED_KEYS"]).render(
            WIREGUARD_ACTIVE_MESHES=meshes, WIREGUARD_SWARM_MANAGER=manager
        )

    def test_a_named_hub_waits_for_its_fixed_spokes_only(self):
        self.assertEqual(
            {"wg0": ["key-echo"]}, self._awaited(["svc-net-wireguard"], {"wg0": HUB})
        )

    def test_the_swarm_manager_waits_for_no_spoke(self):
        groups = ["svc-swarm-manager", "svc-swarm-node", "svc-net-wireguard"]
        self.assertEqual({}, self._awaited(groups, {"wg0": HUB}))

    def test_a_roaming_spoke_waits_for_the_hub_alone(self):
        self.assertEqual(
            {"wg0": ["key-galaxy"]},
            self._awaited(["svc-net-wireguard"], {"wg0": ROAMER}),
        )

    def test_a_full_mesh_member_waits_for_every_peer(self):
        self.assertEqual(
            {"alpha": ["k2", "k3"]},
            self._awaited(["svc-net-wireguard"], {"alpha": FULL_MEMBER}),
        )


class TestTheHubForwards(unittest.TestCase):
    """Only the hub forwards, so a spoke reaches the other spokes through it."""

    VARS: ClassVar[dict]

    @classmethod
    def setUpClass(cls):
        cls.VARS = load_yaml(ROLE / ROLE_FILE_VARS_MAIN)

    def _is_hub(self, meshes: dict) -> bool:
        env = NativeEnvironment(undefined=StrictUndefined)
        return env.from_string(self.VARS["WIREGUARD_IS_HUB"]).render(
            WIREGUARD_ACTIVE_MESHES=meshes
        )

    def test_a_host_that_is_the_hub_of_a_mesh_is_the_hub(self):
        self.assertIs(True, self._is_hub({"wg0": HUB, "alpha": FULL_MEMBER}))

    def test_spokes_and_full_mesh_members_are_no_hub(self):
        for meshes in ({"wg0": ROAMER}, {"alpha": FULL_MEMBER}, {}):
            with self.subTest(meshes=sorted(meshes)):
                self.assertIs(False, self._is_hub(meshes))

    def _sysctl(self, is_hub: bool, scoped: bool) -> dict:
        env = NativeEnvironment(undefined=StrictUndefined)
        env.filters["bool"] = _as_bool
        return env.from_string(self.VARS["WIREGUARD_SYSCTL_PARAMETERS"]).render(
            WIREGUARD_IS_HUB=is_hub, WIREGUARD_PROVIDER_SCOPED=scoped
        )

    def test_the_hub_and_a_scoped_provider_turn_ip_forwarding_on(self):
        for is_hub, scoped in ((True, False), (False, True)):
            with self.subTest(is_hub=is_hub, scoped=scoped):
                self.assertEqual(
                    {"net.ipv4.ip_forward": "1"}, self._sysctl(is_hub, scoped)
                )

    def test_a_spoke_without_a_scoped_provider_leaves_forwarding_alone(self):
        self.assertEqual({}, self._sysctl(False, False))

    def test_a_spoke_sends_the_whole_subnet_to_the_hub(self):
        hub = _peer_blocks(render_interface(ROAMER, PINS))["key-galaxy"]
        self.assertIn("AllowedIPs = 10.0.0.0/24", hub)


class TestTheProviderLeavesTheMeshAlone(unittest.TestCase):
    PROVIDER: ClassVar[dict] = {
        "WIREGUARD_PROVIDER": {
            "enabled": True,
            "address": "10.150.20.30/32",
            "public_key": "provider-key",
            "endpoint": {"host": "vpn.example.org", "port": 1637},
            "allowed_ips": ["0.0.0.0/0"],
            "dns": ["10.128.0.1"],
        },
        "WIREGUARD_PROVIDER_ENABLED": True,
        "WIREGUARD_PROVIDER_INTERFACE": "wg-provider",
        "WIREGUARD_PROVIDER_PLAN": {"scope_v4": ["192.168.243.0/24"]},
        "WIREGUARD_PROVIDER_PRIVATE_KEY": "provider-private-key",
    }

    def test_mesh_interfaces_ignore_the_provider(self):
        for mesh in (HUB, ROAMER, FULL_MEMBER):
            with self.subTest(mesh=mesh["host"]):
                self.assertEqual(
                    render_interface(mesh, PINS),
                    render_interface(mesh, PINS, **self.PROVIDER),
                )
