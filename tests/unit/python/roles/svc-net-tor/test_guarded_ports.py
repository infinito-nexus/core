"""Every port the egress router binds locally is dropped for foreign sources.

The guard chain is the only thing between these listeners and anyone who can
route a packet to the node. A port that is bound but not named in a drop rule
answers the whole reachable network: the transparent proxy relays, the DNSPort
resolves, and the split-DNS forwarder both resolves recursively and hands out
the node's own ``.onion`` records.

This walks the real declaration chain rather than a fixture: ``meta/services.yml``
names the ports tor itself binds, ``vars/main.yml`` turns each into a
``TOR_*_PORT`` variable, and the guard list plus the fragment template spend
those variables on drop rules. A port added to the service declaration without a
rule fails the first test.

The forwarder sits outside that chain because it is not tor's own port: it takes
the well-known resolver port from ``NETWORK_DNS_PORT``, and the host already
assigns that number to whichever resolver owns it. The second test covers it by
name instead.
"""

from __future__ import annotations

import re
import unittest
from ipaddress import ip_network
from types import SimpleNamespace

from ansible.plugins.filter.core import FilterModule
from ansible.plugins.test.core import TestModule
from jinja2 import Environment, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from plugins.lookup.bind_any import BIND_ANY_DUAL_STACK, BIND_ANY_IPV4
from plugins.lookup.tor_socks import resolve_socks_endpoint
from tests.utils.templating import as_lookup, yaml_expression
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.networks.plan import ula_blocks
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

APPLICATION = "svc-net-tor"
ROLE = PROJECT_ROOT / "roles" / APPLICATION
SERVICES = ROLE / ROLE_FILE_META_SERVICES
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
    "TOR_LISTEN_HOSTS",
    "TOR_SOCKS_POLICY_CIDRS",
)
LISTENER_KEYS = ("SocksPort", "TransPort", "DNSPort")

_VARIABLE = re.compile(r"\{\{\s*([A-Z][A-Z0-9_]*)\s*\}\}")
_PORT_KEY = re.compile(r"services\.tor\.ports\.local\.([a-z0-9_]+)")
_DROP_RULE = re.compile(r"^\s*(?!#).*\b(?P<protocol>tcp|udp)\s+dport\b.*\bdrop\b")


def _declared_ports() -> dict[str, int]:
    return load_yaml_any(str(SERVICES))["tor"]["ports"]["local"]


def _port_variables() -> dict[str, str]:
    """Maps each ``TOR_*_PORT`` variable to the port key it reads."""
    declared = load_yaml_any(str(VARS))
    names = {}
    for name, value in declared.items():
        if not isinstance(value, str):
            continue
        key = _PORT_KEY.search(value)
        if key is not None:
            names[name] = key.group(1)
    return names


def _entries_for(variable: str) -> list[dict]:
    """Guard entries whose port comes from *variable*."""
    return [
        entry
        for entry in load_yaml_any(str(VARS))["TOR_EGRESS_GUARDED_PORTS"]
        if _VARIABLE.search(str(entry["port"])).group(1) == variable
    ]


def _guarded_keys() -> set[str]:
    """Port keys that reach a drop rule, through the vars list or the template."""
    variables = _port_variables()
    guarded: set[str] = set()

    for entry in load_yaml_any(str(VARS))["TOR_EGRESS_GUARDED_PORTS"]:
        name = _VARIABLE.search(str(entry["port"]))
        if name is not None and name.group(1) in variables:
            guarded.add(variables[name.group(1)])

    for line in read_text(str(FRAGMENT)).splitlines():
        if _DROP_RULE.match(line) is None:
            continue
        for name in _VARIABLE.findall(line):
            if name in variables:
                guarded.add(variables[name])

    return guarded


class TestGuardedPorts(unittest.TestCase):
    def test_every_locally_bound_port_reaches_a_drop_rule(self) -> None:
        declared = _declared_ports()
        self.assertTrue(declared, f"{SERVICES} declares no local ports")

        unguarded = sorted(set(declared) - _guarded_keys())
        self.assertEqual(
            unguarded,
            [],
            "these ports are bound on the node but no guard rule drops a "
            "foreign source for them, so they answer everything that can route "
            f"to the node: {', '.join(f'{key} ({declared[key]})' for key in unguarded)}",
        )

    def test_the_forwarder_is_guarded_on_both_transports(self) -> None:
        entries = _entries_for("TOR_DNSMASQ_PORT")
        self.assertEqual(
            {entry["protocol"] for entry in entries},
            {"tcp", "udp"},
            "dnsmasq answers on both transports, and a TCP query returns the "
            "same records a UDP one does",
        )

    def test_the_forwarder_admits_every_source_the_node_calls_internal(self) -> None:
        """The resolver may not be stricter than the proxy it sits next to.

        ``internal`` is ``NETWORK_INTERNAL_CIDRS``, the same list ``torrc.j2``
        spends on ``SocksPolicy accept``. ``containers`` is narrower: out of
        ``10.0.0.0/8`` it carries only the docker pool and the exception role,
        which leaves out swarm's ingress network and every overlay docker
        allocates without an ipam block. Guarding the resolver with the narrow
        set hands a source a full SOCKS proxy and refuses it a name lookup.
        """
        self.assertEqual(
            {entry["admitted"] for entry in _entries_for("TOR_DNSMASQ_PORT")},
            {"internal"},
            "the resolver carries ordinary name resolution for everything the "
            "node routes, so it takes the internal set, not the container pools",
        )


def _rendered_guard(**overrides: list[str]) -> tuple[list[dict], list[str]]:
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
        "TOR_EGRESS_CLIENT_IPV6_CIDRS": ["::1/128"],
        "NETWORK_INTERNAL_CIDRS": ["127.0.0.0/8"],
        "TOR_INTERNAL_IPV6_CIDRS": ["::1/128"],
        "TOR_EGRESS_GUARDED_PORTS": guarded,
        "TOR_EGRESS_VIRTUAL_NET_IPV4": "10.240.0.0/12",
        "TOR_TRANS_PORT": "9040",
        "TOR_CONTAINER_DNS_HOST": "",
        **overrides,
    }
    text = environment.from_string(read_text(str(FRAGMENT))).render(variables)
    return guarded, [line.strip() for line in text.splitlines()]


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


def _query(dual: bool):
    applications = {"svc-net-tor": {"services": {"tor": {"ports": {"local": PORTS}}}}}

    def query(name, *terms, **kwargs):
        if name == "bind_any":
            assert terms == (APPLICATION,) and kwargs == {"families": True}
            return [BIND_ANY_IPV4, BIND_ANY_DUAL_STACK] if dual else [BIND_ANY_IPV4]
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
    env = cls(undefined=StrictUndefined, trim_blocks=True)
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


def _torrc(dual: bool, swarm: bool) -> list[str]:
    text = (
        _environment(Environment, dual)
        .from_string(read_text(str(TORRC)))
        .render(
            _flavor(dual),
            SOFTWARE_NAME="Infinito.Nexus",
            TOR_USE_ENTRY_GUARDS=True,
            TOR_FLAVOR="public",
            TOR_EGRESS_ROUTER_ENABLED=True,
            TOR_EGRESS_VIRTUAL_NET_IPV4="10.240.0.0/12",
            IS_SWARM_MODE=swarm,
            TOR_TRANS_PORT=PORTS["trans"],
            TOR_DNS_PORT=PORTS["dns"],
            TOR_CONTAINER_DNS_HOST=BRIDGE,
            TOR_ONION_EXTRA_PORTS=[],
            TOR_HS_BACKEND_HOST=BRIDGE,
        )
    )
    return [line.strip() for line in text.splitlines()]


def _listeners(lines: list[str]) -> list[str]:
    return [line for line in lines if line.startswith(LISTENER_KEYS)]


def _policy(lines: list[str]) -> list[str]:
    return [line for line in lines if line.startswith("SocksPolicy")]


class TestTorListenerFamilies(unittest.TestCase):
    def test_legacy_renders_the_listeners_and_policy_of_main(self) -> None:
        compose = _torrc(dual=False, swarm=False)
        self.assertEqual(
            _listeners(compose),
            [
                "SocksPort 0.0.0.0:9050",
                "TransPort 127.0.0.1:9040",
                "DNSPort 127.0.0.1:9053",
                f"TransPort {BRIDGE}:9040",
                f"DNSPort {BRIDGE}:9053",
            ],
        )
        self.assertEqual(
            _policy(compose),
            [
                *(f"SocksPolicy accept {cidr}" for cidr in INTERNAL),
                "SocksPolicy reject *",
            ],
        )
        self.assertEqual(
            _listeners(_torrc(dual=False, swarm=True)),
            [
                "SocksPort 0.0.0.0:9050",
                "TransPort 0.0.0.0:9040",
                "DNSPort 0.0.0.0:9053",
            ],
        )

    def test_standard_socks_listens_and_accepts_on_both_families(self) -> None:
        lines = _torrc(dual=True, swarm=False)
        self.assertEqual(
            [line for line in _listeners(lines) if line.startswith("SocksPort")],
            ["SocksPort 0.0.0.0:9050", "SocksPort [::]:9050"],
            "Tor sets IPV6_V6ONLY on an IPv6 listener, so each family needs its own",
        )
        bracketed = [f"[{cidr.replace('/', ']/', 1)}" for cidr in CLIENTS6]
        self.assertEqual(
            _policy(lines),
            [
                *(f"SocksPolicy accept {cidr}" for cidr in INTERNAL),
                *(f"SocksPolicy accept {cidr}" for cidr in bracketed),
                "SocksPolicy reject *",
            ],
        )

    def test_standard_swarm_binds_every_port_on_both_families(self) -> None:
        self.assertEqual(
            _listeners(_torrc(dual=True, swarm=True)),
            [
                "SocksPort 0.0.0.0:9050",
                "SocksPort [::]:9050",
                "TransPort 0.0.0.0:9040",
                "DNSPort 0.0.0.0:9053",
                "TransPort [::]:9040",
                "DNSPort [::]:9053",
            ],
        )

    def test_compose_transparent_ports_stay_on_the_ipv4_onion_redirect(self) -> None:
        self.assertEqual(
            [
                line
                for line in _listeners(_torrc(dual=True, swarm=False))
                if not line.startswith("SocksPort")
            ],
            [
                "TransPort 127.0.0.1:9040",
                "DNSPort 127.0.0.1:9053",
                f"TransPort {BRIDGE}:9040",
                f"DNSPort {BRIDGE}:9053",
            ],
        )
        self.assertIn("['ipv4']", load_yaml_any(str(VARS))["TOR_CONTAINER_DNS_HOST"])
        _, guard = _rendered_guard(TOR_CONTAINER_DNS_HOST=BRIDGE)
        self.assertEqual(
            [line for line in guard if "redirect" in line or "dnat" in line],
            [
                "ip daddr 10.240.0.0/12 meta l4proto tcp redirect to :9040",
                f"ip daddr 10.240.0.0/12 meta l4proto tcp dnat ip to {BRIDGE}:9040",
            ],
            "onion names map into the IPv4 virtual network and dnsmasq filters "
            "AAAA, so no IPv6 packet is redirected to the transparent port",
        )


if __name__ == "__main__":
    unittest.main()
