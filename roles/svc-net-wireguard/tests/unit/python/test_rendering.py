from __future__ import annotations

import importlib.util
import shlex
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

SUBNET6 = "fd12:3456:789a:2100::/64"
DUAL_HUB = {
    **HUB,
    "overlay": "dual",
    "address6": "fd12:3456:789a:2100::1",
    "subnet6": SUBNET6,
    "peers": [
        {**FIXED_SPOKE, "allowed_ips": "10.0.0.11/32, fd12:3456:789a:2100::b/128"}
    ],
}
DUAL_ROAMER = {
    **ROAMER,
    "overlay": "dual",
    "address6": "fd12:3456:789a:2100::5",
    "subnet6": SUBNET6,
    "peers": [{**HUB_PEER, "allowed_ips": f"10.0.0.0/24, {SUBNET6}"}],
}

FIREWALL_FILE = "/etc/nftables.d/svc-net-wireguard.conf"
FIREWALL_TABLE = "infinito_svc_net_wireguard"

HUB_CONF = """[Interface]
Address = 10.0.0.1/24
PrivateKey = private-key-stub
MTU = 1360

ListenPort = 51871

PreUp = nft -f /etc/nftables.d/svc-net-wireguard.conf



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

PreUp = nft -f /etc/nftables.d/svc-net-wireguard.conf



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

PreUp = nft -f /etc/nftables.d/svc-net-wireguard.conf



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


def _render_var(name: str, **context) -> Any:
    env = NativeEnvironment(undefined=StrictUndefined)
    env.filters.update(_filters())
    return env.from_string(load_yaml(ROLE / ROLE_FILE_VARS_MAIN)[name]).render(
        **context
    )


def _template_environment(**options) -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(ROLE / "templates")),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
        keep_trailing_newline=True,
        **options,
    )
    env.filters.update(_filters())
    env.filters["quote"] = shlex.quote
    return env


def render_interface_loading(mesh: dict, pins: dict, firewall_file: str) -> str:
    """The wg-quick file the role renders for one interface.

    Args:
        mesh: one entry of ``networks.interfaces``.
        pins: mesh name to each dialled endpoint and the address it dials.
        firewall_file: the nft fragment the interface loads before it comes up.
    """
    return (
        _template_environment()
        .get_template("wg.conf.j2")
        .render(
            mesh=mesh,
            WIREGUARD_PRIVATE_KEY="private-key-stub",
            wireguard_mtu=1360,
            wireguard_pins=pins,
            wireguard_firewall_file=firewall_file,
        )
    )


def render_interface(mesh: dict, pins: dict) -> str:
    """The wg-quick file the role renders for one interface at the role's fragment.

    Args:
        mesh: one entry of ``networks.interfaces``.
        pins: mesh name to each dialled endpoint and the address it dials.
    """
    return render_interface_loading(mesh, pins, FIREWALL_FILE)


def render_firewall(meshes: dict) -> str:
    """The nft fragment the role loads for every mesh this host belongs to.

    Args:
        meshes: mesh name to its entry of ``networks.interfaces``.
    """
    return (
        _template_environment(trim_blocks=True)
        .get_template("nftables.conf.j2")
        .render(
            FIREWALL_TABLE=FIREWALL_TABLE,
            WIREGUARD_ACTIVE_MESHES=meshes,
            WIREGUARD_MESH_NAMES=_render_var(
                "WIREGUARD_MESH_NAMES", WIREGUARD_ACTIVE_MESHES=meshes
            ),
            WIREGUARD_HUB_MESHES=_render_var(
                "WIREGUARD_HUB_MESHES", WIREGUARD_ACTIVE_MESHES=meshes
            ),
        )
    )


def _chain(rendered: str, name: str) -> list[str]:
    lines = [line.strip() for line in rendered.splitlines()]
    start = lines.index(f"chain {name} {{") + 1
    return lines[start : lines.index("}", start)]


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


class TestAnUnmarkedMeshRendersByteForByte(unittest.TestCase):
    def test_the_hub(self):
        self.assertEqual(HUB_CONF, render_interface(HUB, PINS))

    def test_the_roaming_spoke(self):
        self.assertEqual(ROAMER_CONF, render_interface(ROAMER, PINS))

    def test_the_full_mesh_member(self):
        self.assertEqual(FULL_MEMBER_CONF, render_interface(FULL_MEMBER, PINS))


class TestTheFirewallHook(unittest.TestCase):
    def test_every_interface_loads_the_fragment_before_it_comes_up(self):
        for mesh in (HUB, ROAMER, FULL_MEMBER, DUAL_HUB):
            with self.subTest(mesh=mesh["host"]):
                self.assertIn(
                    f"PreUp = nft -f {FIREWALL_FILE}\n", render_interface(mesh, PINS)
                )

    def test_a_path_the_shell_would_split_is_quoted(self):
        self.assertIn(
            "PreUp = nft -f '/etc/nft rules/wg.conf'\n",
            render_interface_loading(HUB, PINS, "/etc/nft rules/wg.conf"),
        )


class TestTheDualOverlay(unittest.TestCase):
    def test_the_hub_holds_an_ipv4_and_an_ipv6_address(self):
        self.assertIn(
            "Address = 10.0.0.1/24, fd12:3456:789a:2100::1/64\n",
            render_interface(DUAL_HUB, PINS),
        )

    def test_the_hub_pins_a_spoke_to_one_address_per_family(self):
        peers = _peer_blocks(render_interface(DUAL_HUB, PINS))
        self.assertIn(
            "AllowedIPs = 10.0.0.11/32, fd12:3456:789a:2100::b/128\n", peers["key-echo"]
        )

    def test_a_spoke_routes_both_subnets_through_the_hub(self):
        rendered = render_interface(DUAL_ROAMER, PINS)
        self.assertIn("Address = 10.0.0.5/24, fd12:3456:789a:2100::5/64\n", rendered)
        self.assertIn(f"AllowedIPs = 10.0.0.0/24, {SUBNET6}\n", rendered)

    def test_the_underlay_endpoint_is_unchanged(self):
        self.assertIn("Endpoint = 192.0.2.1:51871", render_interface(DUAL_ROAMER, PINS))

    def test_a_dual_mesh_the_cli_never_addressed_is_refused(self):
        unaddressed = {
            key: value for key, value in DUAL_HUB.items() if key != "address6"
        }
        with self.assertRaisesRegex(ValueError, "cli.administration.inventory.mesh"):
            render_interface(unaddressed, PINS)


V4_SOURCE = "10.100.0.11/32"
V6_SOURCE = "fd12:3456:789a:2101::b/128"
V4_RANGE = "10.100.1.0/24"
V6_RANGE = "fd12:3456:789a:2101::/64"
FIREWALLED = {
    "theta": {
        "name": "theta",
        "is_hub": True,
        "overlay": "dual",
        "forwards": [
            {"sources": [V4_SOURCE, V6_SOURCE], "ranges": [V4_RANGE, V6_RANGE]}
        ],
    },
    "wg0": {
        "name": "wg0",
        "is_hub": True,
        "forwards": [
            {
                "sources": ["10.100.0.12/32", "10.100.0.13/32"],
                "ranges": ["10.100.0.0/16"],
            }
        ],
    },
    "kappa": {"name": "kappa", "is_hub": False, "overlay": "dual"},
}


def _passes(match: str, sources: str, ranges: str) -> str:
    return (
        f'oifname {{ "theta", "wg0" }} {match} saddr {{ {sources} }} '
        f"{match} daddr {{ {ranges} }} return"
    )


PASS_REPLIES = ["ct state established,related return", "ct status dnat return"]


class TestTheForwardingFragment(unittest.TestCase):
    def setUp(self):
        self.rendered = render_firewall(FIREWALLED)

    def test_it_replaces_its_own_table(self):
        self.assertTrue(
            self.rendered.startswith(
                f"table inet {FIREWALL_TABLE}\n"
                f"delete table inet {FIREWALL_TABLE}\n"
                f"table inet {FIREWALL_TABLE} {{\n"
            )
        )

    def test_traffic_entering_a_mesh_meets_that_meshs_chain(self):
        self.assertEqual(
            [
                "type filter hook forward priority filter; policy accept;",
                'iifname "kappa" jump mesh_kappa',
                'iifname "theta" jump mesh_theta',
                'iifname "wg0" jump mesh_wg0',
            ],
            _chain(self.rendered, "forward"),
        )

    def test_a_dual_hub_passes_each_family_only_from_its_spokes_into_their_routes(
        self,
    ):
        self.assertEqual(
            [
                *PASS_REPLIES,
                _passes("ip", V4_SOURCE, V4_RANGE),
                _passes("ip6", V6_SOURCE, V6_RANGE),
                "counter drop",
            ],
            _chain(self.rendered, "mesh_theta"),
        )

    def test_an_ipv4_hub_passes_no_ipv6(self):
        self.assertEqual(
            [
                *PASS_REPLIES,
                _passes("ip", "10.100.0.12/32, 10.100.0.13/32", "10.100.0.0/16"),
                "counter drop",
            ],
            _chain(self.rendered, "mesh_wg0"),
        )

    def test_a_spoke_forwards_nothing_but_replies_and_published_ports(self):
        self.assertEqual(
            [*PASS_REPLIES, "counter drop"], _chain(self.rendered, "mesh_kappa")
        )


class TestTheOverlayWiring(unittest.TestCase):
    def test_only_the_meshes_this_host_hubs_are_forwarding_targets(self):
        self.assertEqual(
            ["theta", "wg0"],
            _render_var("WIREGUARD_HUB_MESHES", WIREGUARD_ACTIVE_MESHES=FIREWALLED),
        )

    def test_a_host_that_hubs_a_dual_mesh_forwards_ipv6(self):
        self.assertTrue(
            _render_var("WIREGUARD_HUB_DUAL", WIREGUARD_ACTIVE_MESHES=FIREWALLED)
        )

    def test_a_spoke_of_a_dual_mesh_does_not(self):
        meshes = {"kappa": FIREWALLED["kappa"], "wg0": {**HUB, "is_hub": False}}
        self.assertFalse(
            _render_var("WIREGUARD_HUB_DUAL", WIREGUARD_ACTIVE_MESHES=meshes)
        )

    def test_the_hub_of_an_ipv4_mesh_does_not(self):
        self.assertFalse(
            _render_var("WIREGUARD_HUB_DUAL", WIREGUARD_ACTIVE_MESHES={"wg0": HUB})
        )

    def test_the_gate_pings_every_dialled_peer_in_each_family_it_holds(self):
        peers = [
            {**HUB_PEER, "address6": "fd12:3456:789a:2100::1"},
            {**FIXED_SPOKE, "host": "host-2"},
        ]
        self.assertEqual(
            ["10.0.0.1", "fd12:3456:789a:2100::1", "10.0.0.11"],
            _render_var("WIREGUARD_EXPECTED_PEERS", WIREGUARD_DIALLED_PEERS=peers),
        )

    def test_the_icmp_headers_are_the_ipv4_and_ipv6_echo_overheads(self):
        declared = load_yaml(ROLE / ROLE_FILE_VARS_MAIN)
        self.assertEqual(
            (28, 48),
            (
                declared["WIREGUARD_ICMP_HEADER_BYTES_IPV4"],
                declared["WIREGUARD_ICMP_HEADER_BYTES_IPV6"],
            ),
        )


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

    def _overhead(self, meshes: dict, pins: dict) -> tuple[list, int]:
        targets = self._render(
            "WIREGUARD_PMTU_TARGETS",
            WIREGUARD_ACTIVE_MESHES=meshes,
            wireguard_pins=pins,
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

    def test_a_spoke_sends_the_whole_subnet_to_the_hub(self):
        hub = _peer_blocks(render_interface(ROAMER, PINS))["key-galaxy"]
        self.assertIn("AllowedIPs = 10.0.0.0/24", hub)
