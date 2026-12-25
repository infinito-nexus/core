# covers: roles/svc-net-tor/vars/main.yml roles/svc-net-tor/templates/nftables.conf.j2 roles/svc-net-tor/templates/torrc.j2
"""Which families Tor's listeners and its egress guard serve per flavor."""

from __future__ import annotations

import unittest
from ipaddress import IPv4Address, ip_address, ip_network
from types import SimpleNamespace

from ansible.plugins.filter.core import FilterModule
from ansible.plugins.test.core import TestModule
from jinja2 import Environment, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from plugins.lookup.tor_socks import resolve_socks_endpoint
from tests.utils.templating import as_lookup, yaml_expression
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.networks.plan import ula_blocks
from utils.networks.tor_egress import plan as tor_egress_plan
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

APPLICATION = "svc-net-tor"
ROLE = PROJECT_ROOT / "roles" / APPLICATION
VARS = ROLE / ROLE_FILE_VARS_MAIN
FRAGMENT = ROLE / "templates/nftables.conf.j2"
TORRC = ROLE / "templates/torrc.j2"

PORTS = {"socks": 9050, "trans": 9040, "dns": 9053}
BRIDGE = "10.208.0.1"
LOOPBACK6 = "::1/128"
INTERNAL = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
BLOCKS = ula_blocks("fd3f:6fa1:8374::/48")
CLIENTS6 = [LOOPBACK6, BLOCKS["role"], BLOCKS["docker"], BLOCKS["swarm"]]
ROLE_SUBNET = "10.192.74.0/24"
ROLE_SUBNET6 = "fd3f:6fa1:8374:4a::/64"
DERIVED = (
    "TOR_IPV6_ACTIVE",
    "TOR_IPV6_CLIENT_CIDRS",
    "TOR_EGRESS_CLIENT_IPV6_CIDRS",
    "TOR_INTERNAL_IPV6_CIDRS",
)
LISTENER_KEYS = ("SocksPort", "TransPort", "DNSPort")
EMPTY_LISTS = {
    "tor": {"include": [], "except": []},
    "direct": {"include": [], "except": []},
}
ROUTES = ("onion", "all")


def _rendered_guard(route: str = "onion", **overrides) -> tuple[list[dict], list[str]]:
    environment = Environment(
        trim_blocks=True,
        autoescape=select_autoescape(default_for_string=False),
    )
    guarded = [
        {**entry, "port": str(9000 + index)}
        for index, entry in enumerate(
            load_yaml_any(str(VARS))["TOR_EGRESS_GUARDED_PORTS"]
        )
    ]
    variables = {
        "FIREWALL_TABLE": "probe",
        "TOR_EGRESS_CLIENT_CIDRS": ["127.0.0.0/8"],
        "TOR_EGRESS_CLIENT_IPV6_CIDRS": [LOOPBACK6],
        "NETWORK_INTERNAL_CIDRS": ["127.0.0.0/8"],
        "TOR_INTERNAL_IPV6_CIDRS": [LOOPBACK6],
        "TOR_EGRESS_GUARDED_PORTS": guarded,
        "TOR_CHUTNEY_GUARDED_PORTS": [],
        "TOR_EGRESS_VIRTUAL_NET_IPV4": "10.240.0.0/12",
        "TOR_TRANS_PORT": str(PORTS["trans"]),
        "TOR_DNSMASQ_PORT": "53",
        "TOR_DNSMASQ_UID": 977,
        "TOR_DNS_UPSTREAMS": ["172.30.0.53"],
        "TOR_EGRESS_CT_MARK": "0x544f5200",
        "TOR_EGRESS_NFTSET_TIMEOUT": "1h",
        "TOR_EGRESS_SOCKET_UID": 0,
        "TOR_EGRESS_SOCKET_GID": 9050,
        "TOR_EGRESS_RESOLVER_PORTS": [53, 853],
        "TOR_EGRESS_RESOLVER_CIDRS": ["127.0.0.0/8"],
        "TOR_EGRESS_NONROUTABLE_IPV4": ["169.254.0.0/16"],
        "TOR_EGRESS_LOCAL_IPV6": ["::1"],
        "TOR_CONTAINER_DNS_HOST": BRIDGE,
        "TOR_EGRESS_ROUTE": route,
        "TOR_NODE_ROUTES": True,
        "TOR_EGRESS_PLAN": tor_egress_plan(EMPTY_LISTS, route),
        **overrides,
    }
    text = environment.from_string(read_text(str(FRAGMENT))).render(variables)
    return guarded, [line.strip() for line in text.splitlines()]


def _query(dual: bool):
    applications = {"svc-net-tor": {"services": {"tor": {"ports": {"local": PORTS}}}}}

    def query(name, *terms, **kwargs):
        if name == "role_subnets":
            assert terms == (APPLICATION,) and not kwargs
            return [[ROLE_SUBNET, ROLE_SUBNET6] if dual else [ROLE_SUBNET]]
        if name == "address_plan":
            assert terms == ("blocks",) and not kwargs
            return [BLOCKS if dual else {}]
        if name == "tor_socks":
            return [resolve_socks_endpoint(applications, *terms)]
        if name == "volume":
            return [SimpleNamespace(target="/var/lib/tor")]
        raise AssertionError(f"unexpected lookup {name}")

    return query


def _environment(cls, dual: bool):
    env = cls(
        undefined=StrictUndefined,
        trim_blocks=True,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters.update(FilterModule().filters())
    env.tests.update(TestModule().tests())
    query = _query(dual)
    env.globals["query"] = query
    env.globals["lookup"] = lambda *terms, **kwargs: as_lookup(query(*terms, **kwargs))
    return env


def _flavor(dual: bool) -> dict:
    declared = load_yaml_any(str(VARS))
    native = _environment(NativeEnvironment, dual)
    context = {
        "application_id": APPLICATION,
        "NETWORK_LOOPBACK_IPV6_CIDR": LOOPBACK6,
        "NETWORK_INTERNAL_IPV6_CIDRS": [LOOPBACK6],
        "NETWORK_INTERNAL_CIDRS": INTERNAL,
    }
    for name in DERIVED:
        context[name] = native.from_string(yaml_expression(declared[name])).render(
            context
        )
    return context


def _torrc(dual: bool, route: str) -> list[str]:
    text = (
        _environment(Environment, dual)
        .from_string(read_text(str(TORRC)))
        .render(
            _flavor(dual),
            SOFTWARE_NAME="Infinito.Nexus",
            TOR_NODE_BRIDGE=BRIDGE,
            TOR_USE_ENTRY_GUARDS=True,
            TOR_FLAVOR="public",
            TOR_NODE_ROUTES=True,
            TOR_EGRESS_PLAN=tor_egress_plan(EMPTY_LISTS, route),
            TOR_EGRESS_VIRTUAL_NET_IPV4="10.240.0.0/12",
            TOR_TRANS_PORT=PORTS["trans"],
            TOR_DNS_PORT=PORTS["dns"],
            tor_node="node",
            STACK_HOST="node",
            TOR_ONION_EXTRA_PORTS=[],
            TOR_HS_BACKEND_HOST=BRIDGE,
        )
    )
    return [line.strip() for line in text.splitlines()]


def _listen_host(line: str) -> str:
    return line.split(" ", 1)[1].rsplit(":", 1)[0]


class TestGuardCoversIpv6(unittest.TestCase):
    def test_every_guarded_port_drops_foreign_ipv6(self) -> None:
        guarded, lines = _rendered_guard()
        for entry in guarded:
            with self.subTest(entry=entry):
                self.assertIn(
                    f"ip6 saddr != @{entry['admitted']}_ipv6 "
                    f"{entry['protocol']} dport {entry['port']} drop",
                    lines,
                    "an `ip saddr` rule never matches an IPv6 packet, so without "
                    "its ip6 twin the port answers every IPv6 source",
                )

    def test_every_admitted_set_has_an_ipv6_twin(self) -> None:
        guarded, lines = _rendered_guard()
        for admitted in {entry["admitted"] for entry in guarded}:
            with self.subTest(admitted=admitted):
                self.assertIn(f"set {admitted}_ipv6 {{", lines)

    def test_legacy_ipv6_sets_admit_loopback_only(self) -> None:
        flavor = _flavor(dual=False)
        self.assertEqual(flavor["TOR_EGRESS_CLIENT_IPV6_CIDRS"], [LOOPBACK6])
        self.assertEqual(flavor["TOR_INTERNAL_IPV6_CIDRS"], [LOOPBACK6])

    def test_standard_ipv6_sets_admit_the_deployment_blocks(self) -> None:
        flavor = _flavor(dual=True)
        _, lines = _rendered_guard(
            TOR_EGRESS_CLIENT_IPV6_CIDRS=flavor["TOR_EGRESS_CLIENT_IPV6_CIDRS"],
            TOR_INTERNAL_IPV6_CIDRS=flavor["TOR_INTERNAL_IPV6_CIDRS"],
        )
        self.assertEqual(
            lines.count(f"elements = {{ {', '.join(CLIENTS6)} }}"),
            2,
            "both IPv6 sets admit loopback and the role, docker and swarm blocks "
            "of the deployment ULA, the twins of what the IPv4 sets admit",
        )
        self.assertTrue(
            ip_network(ROLE_SUBNET6).subnet_of(ip_network(BLOCKS["role"])),
            "a dual-stack client sits in a /64 of the role block",
        )

    def test_no_ipv6_packet_is_redirected_to_the_transparent_port(self) -> None:
        for route in ROUTES:
            _, lines = _rendered_guard(route=route)
            redirects = [line for line in lines if "redirect" in line or "dnat" in line]
            with self.subTest(route=route):
                self.assertTrue(redirects)
                for line in redirects:
                    self.assertTrue(
                        line.startswith(("ip ", "meta nfproto ipv4 ")), line
                    )


class TestTorListensOnIpv4Literals(unittest.TestCase):
    def test_both_flavors_render_the_same_listeners_and_policy(self) -> None:
        for route in ROUTES:
            with self.subTest(route=route):
                legacy = _torrc(dual=False, route=route)
                standard = _torrc(dual=True, route=route)
                kept = [
                    line
                    for line in legacy
                    if line.startswith((*LISTENER_KEYS, "SocksPolicy"))
                ]
                self.assertTrue(kept)
                self.assertEqual(
                    kept,
                    [
                        line
                        for line in standard
                        if line.startswith((*LISTENER_KEYS, "SocksPolicy"))
                    ],
                )

    def test_every_listener_binds_an_ipv4_address(self) -> None:
        for route in ROUTES:
            listeners = [
                line
                for line in _torrc(dual=True, route=route)
                if line.startswith(LISTENER_KEYS)
            ]
            with self.subTest(route=route):
                self.assertTrue(listeners)
                for line in listeners:
                    self.assertIsInstance(ip_address(_listen_host(line)), IPv4Address)


if __name__ == "__main__":
    unittest.main()
