from __future__ import annotations

import re
import unittest
from typing import Any

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.networks.wireguard_provider import plan
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from ._nft import PRIORITIES, Packet, Ruleset

ROLE = f"{PROJECT_ROOT}/roles/svc-net-wireguard"
TEMPLATE = f"{ROLE}/templates/nftables.conf.j2"
DECLARED = load_yaml_any(f"{ROLE}/{ROLE_FILE_VARS_MAIN}")
NETWORKS = load_yaml_any(f"{PROJECT_ROOT}/group_vars/all/08_networks.yml")
TUNNEL = DECLARED["WIREGUARD_PROVIDER_INTERFACE"]
DNS_PORT = int(NETWORKS["NETWORK_DNS_PORT"])
INTERNAL = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
LOCAL_V4 = [*INTERNAL, "169.254.0.0/16", "224.0.0.0/4", "255.255.255.255"]
AFTER_SCOPE_DROP = "    ip daddr @scope_v4 ct direction reply accept\n"
INTERFACE_DROP = f'    iifname @scope_ifaces oifname != "{TUNNEL}" drop\n'
SCOPE_DROP = "    ip saddr @scope_v4 drop\n" + INTERFACE_DROP + AFTER_SCOPE_DROP

BRIDGE_MEMBER = "192.168.243.10"
ROLE_MEMBER = "192.168.101.5"
SECOND_HOME = "172.18.0.5"
INTERNET = "198.51.100.30"
UNADDRESSED = "0.0.0.0"  # noqa: S104 - a DHCP discover source, no bind address
LAN_CLIENT = "192.168.1.30"
LAN_TARGET = "192.168.1.20"
CENTRAL = "10.100.0.1"
BACKUP = "10.100.1.1"
UPLINK = "eth0"
SHARED = "br-shared"

MESHES = {
    "wg0": {"name": "wg0", "peers": [{"host": "central", "address": CENTRAL}]},
    "wg1": {"name": "wg1", "peers": [{"host": "backup", "address": BACKUP}]},
}


def _profile(**overrides) -> dict:
    profile = {
        "enabled": True,
        "dns": ["10.128.0.1", "10.128.0.2"],
        "scope": {
            "roles": ["web-app-agent"],
            "bridges": [{"name": "agentbr0", "subnet": "192.168.243.0/24"}],
        },
        "forwards": [
            {
                "port": 51413,
                "protocol": "tcp",
                "target": BRIDGE_MEMBER,
                "target_port": 51413,
            },
            {
                "port": 6881,
                "protocol": "udp",
                "target": BRIDGE_MEMBER,
                "target_port": 6891,
            },
        ],
        "lan_ports": [
            {"port": 8080, "protocol": "tcp"},
            {"port": 5353, "protocol": "udp"},
        ],
        "lan_egress": [{"address": LAN_TARGET, "port": 8123, "protocol": "tcp"}],
        "mesh": [{"mesh": "wg0", "host": "central", "port": 4000, "protocol": "tcp"}],
    }
    profile.update(overrides)
    return profile


UNSCOPED = _profile(
    scope={"roles": [], "bridges": []},
    forwards=[],
    lan_ports=[],
    lan_egress=[],
    mesh=[],
)


def _plan(profile: dict) -> dict:
    return plan(
        profile,
        meshes=MESHES,
        role_subnets={"web-app-agent": "192.168.101.0/24"},
        local_v4=LOCAL_V4,
    )


PLANNED = _plan(_profile())
ROLE_BRIDGE = PLANNED["bridges"]["web-app-agent"]


def render(profile: dict | None = None, source: str | None = None, **extra: Any) -> str:
    environment = Environment(
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    return environment.from_string(source or read_text(TEMPLATE)).render(
        FIREWALL_TABLE="infinito_svc_net_wireguard",
        WIREGUARD_PROVIDER_INTERFACE=TUNNEL,
        WIREGUARD_PROVIDER_PLAN=_plan(profile or _profile()),
        NETWORK_DNS_PORT=DNS_PORT,
        **extra,
    )


def _plant(rendered: str, before: str, rule: str) -> str:
    planted = rendered.replace(before, f"    {rule}\n{before}", 1)
    if planted == rendered:
        raise AssertionError(f"{before!r} is not in the ruleset")
    return planted


def _outbound(daddr: str, oif: str, saddr: str = ROLE_MEMBER, **fields: Any) -> Packet:
    return Packet(iif=ROLE_BRIDGE, oif=oif, saddr=saddr, daddr=daddr, **fields)


SECOND_HOME_CASES = {
    "a second-home source over the uplink": _outbound(
        INTERNET, UPLINK, saddr=SECOND_HOME, dport=443
    ),
    "a second-home source over a listed mesh port": _outbound(
        CENTRAL, "wg0", saddr=SECOND_HOME, dport=4000
    ),
    "a second-home source to a lan_egress triple": Packet(
        iif="agentbr0", oif=UPLINK, saddr=SECOND_HOME, daddr=LAN_TARGET, dport=8123
    ),
}


def egress_findings(ruleset: Ruleset) -> list[str]:
    cases = {
        **SECOND_HOME_CASES,
        "internet over the uplink": _outbound(INTERNET, UPLINK, dport=443),
        "internet over a shared network": _outbound(INTERNET, SHARED, dport=443),
        "internet over a mesh": _outbound(INTERNET, "wg0", dport=443),
        "the lan beyond lan_egress": _outbound(LAN_CLIENT, UPLINK, dport=8123),
        "lan_egress address on another port": _outbound(LAN_TARGET, UPLINK, dport=8124),
        "lan_egress port over udp": _outbound(
            LAN_TARGET, UPLINK, proto="udp", dport=8123
        ),
        "a mesh peer on an unlisted port": _outbound(CENTRAL, "wg0", dport=4001),
        "a mesh peer on an unlisted mesh": _outbound(BACKUP, "wg1", dport=4000),
        "a listed mesh port beside its mesh": _outbound(CENTRAL, UPLINK, dport=4000),
    }
    return [
        label
        for label, packet in cases.items()
        if not ruleset.dropped("forward", packet)
    ]


def admitted_findings(ruleset: Ruleset) -> list[str]:
    cases = {
        "internet through the tunnel": _outbound(INTERNET, TUNNEL, dport=443),
        "the other scope subnet": _outbound(BRIDGE_MEMBER, "agentbr0", dport=22),
        "a listed mesh port": _outbound(CENTRAL, "wg0", dport=4000),
        "a listed lan_egress triple": _outbound(LAN_TARGET, UPLINK, dport=8123),
        "a reply to a lan client": _outbound(
            LAN_CLIENT, UPLINK, direction="reply", state="established"
        ),
    }
    return [
        label for label, packet in cases.items() if ruleset.dropped("forward", packet)
    ]


def _inbound(iif: str, saddr: str, dport: int, **fields: Any) -> Packet:
    return Packet(
        iif=iif, oif="agentbr0", saddr=saddr, daddr=BRIDGE_MEMBER, dport=dport, **fields
    )


def inbound_findings(ruleset: Ruleset) -> list[str]:
    cases = {
        "the tunnel without a forward": _inbound(TUNNEL, INTERNET, 22),
        "the tunnel on a forward without its dnat": _inbound(TUNNEL, INTERNET, 51413),
        "the tunnel to an unlisted target port": _inbound(
            TUNNEL, INTERNET, 51414, dnat=True
        ),
        "the lan on an unlisted port": _inbound(UPLINK, LAN_CLIENT, 8081),
        "the lan on a port translated from an unlisted one": _inbound(
            UPLINK, LAN_CLIENT, 8080, original_dport=8081, dnat=True
        ),
        "a mesh on a lan port": _inbound("wg0", CENTRAL, 8080),
        "the tunnel on a lan port": _inbound(TUNNEL, INTERNET, 8080),
        "an internet source on a lan port": _inbound(UPLINK, INTERNET, 8080),
        "the tunnel into the lan": Packet(
            iif=TUNNEL, oif=UPLINK, saddr=INTERNET, daddr=LAN_TARGET, dport=22
        ),
    }
    return [
        label
        for label, packet in cases.items()
        if not ruleset.dropped("forward", packet)
    ]


def listed_inbound_findings(ruleset: Ruleset) -> list[str]:
    cases = {
        "a tcp forward": _inbound(TUNNEL, INTERNET, 51413, dnat=True),
        "a udp forward to its target port": _inbound(
            TUNNEL, INTERNET, 6891, proto="udp", dnat=True, original_dport=6881
        ),
        "a reply from the internet": _inbound(
            TUNNEL, INTERNET, 40000, direction="reply", state="established"
        ),
        "the lan on tcp 8080": _inbound(UPLINK, LAN_CLIENT, 8080),
        "the lan on udp 5353": _inbound(UPLINK, LAN_CLIENT, 5353, proto="udp"),
    }
    return [
        label for label, packet in cases.items() if ruleset.dropped("forward", packet)
    ]


def ipv6_findings(source: str | None = None) -> list[str]:
    found = []
    for enabled in (True, False):
        ruleset = Ruleset(render(source=source, NETWORK_IPV6_ENABLED=enabled))
        for label, packet, dropped in (
            (
                "from a scope bridge",
                Packet(iif="agentbr0", oif=UPLINK, family="ipv6"),
                True,
            ),
            (
                "from a role bridge",
                Packet(iif=ROLE_BRIDGE, oif=UPLINK, family="ipv6"),
                True,
            ),
            (
                "to a scope bridge",
                Packet(iif=UPLINK, oif="agentbr0", family="ipv6"),
                True,
            ),
            (
                "between other interfaces",
                Packet(iif=UPLINK, oif=SHARED, family="ipv6"),
                False,
            ),
        ):
            if ruleset.dropped("forward", packet) != dropped:
                found.append(f"IPv6 enabled {enabled}: {label}")
    return found


def spoof_findings(ruleset: Ruleset) -> list[str]:
    cases = {
        "an internet source on dhcp": (
            Packet(
                iif=ROLE_BRIDGE,
                saddr=INTERNET,
                daddr="192.168.1.2",
                proto="udp",
                dport=67,
            ),
            True,
        ),
        "an internet source routed onward": (
            _outbound(INTERNET, UPLINK, saddr=INTERNET),
            True,
        ),
        "a second-home source on a scope bridge": (
            _outbound(INTERNET, TUNNEL, saddr=SECOND_HOME),
            True,
        ),
        "ipv6 on a scope bridge": (Packet(iif="agentbr0", family="ipv6"), True),
        "a scope member": (_outbound(INTERNET, TUNNEL), False),
        "a dhcp discover without an address": (
            Packet(
                iif=ROLE_BRIDGE,
                saddr=UNADDRESSED,
                daddr="255.255.255.255",
                proto="udp",
                dport=67,
            ),
            False,
        ),
        "an internet source on the uplink": (
            Packet(iif=UPLINK, saddr=INTERNET, daddr="192.168.1.2", dport=22),
            False,
        ),
    }
    return [
        label
        for label, (packet, dropped) in cases.items()
        if ruleset.dropped("prerouting_spoof", packet) != dropped
    ]


class TestKillswitch(unittest.TestCase):
    def setUp(self) -> None:
        self.rendered = render()
        self.ruleset = Ruleset(self.rendered)

    def test_scope_leaves_only_through_the_tunnel_and_its_allowlists(self) -> None:
        self.assertEqual([], egress_findings(self.ruleset))
        self.assertEqual([], admitted_findings(self.ruleset))

    def test_the_egress_check_catches_an_uplink_accept(self) -> None:
        for planted in (
            f'ip saddr @scope_v4 oifname "{UPLINK}" accept',
            f'oifname "{UPLINK}" accept',
            "ip saddr @scope_v4 ct direction original ip daddr @local_v4 accept",
            'ip saddr @scope_v4 oifname "wg0" accept',
        ):
            with self.subTest(planted=planted):
                broken = Ruleset(_plant(self.rendered, SCOPE_DROP, planted))
                self.assertTrue(egress_findings(broken))

    def test_the_egress_check_catches_a_missing_scope_drop(self) -> None:
        text = self.rendered.replace(SCOPE_DROP, AFTER_SCOPE_DROP, 1)
        self.assertNotEqual(self.rendered, text)
        self.assertTrue(egress_findings(Ruleset(text)))

    def test_the_egress_check_catches_a_source_only_killswitch(self) -> None:
        text = self.rendered.replace(INTERFACE_DROP, "", 1)
        self.assertNotEqual(self.rendered, text)
        self.assertEqual(list(SECOND_HOME_CASES), egress_findings(Ruleset(text)))

    def test_a_second_home_leaves_only_through_the_tunnel(self) -> None:
        self.assertFalse(
            self.ruleset.dropped(
                "forward", _outbound(INTERNET, TUNNEL, saddr=SECOND_HOME)
            )
        )
        beside = Packet(iif=SHARED, oif=UPLINK, saddr=SECOND_HOME, daddr=INTERNET)
        self.assertFalse(self.ruleset.dropped("forward", beside))

    def test_nothing_enters_the_scope_beyond_the_listed_flows(self) -> None:
        self.assertEqual([], inbound_findings(self.ruleset))
        self.assertEqual([], listed_inbound_findings(self.ruleset))

    def test_the_inbound_check_catches_an_open_tunnel_and_a_translated_port(
        self,
    ) -> None:
        open_tunnel = Ruleset(
            self.rendered.replace(
                f'    iifname "{TUNNEL}" drop\n    ip daddr', "    ip daddr"
            )
        )
        self.assertTrue(inbound_findings(open_tunnel))
        translated = Ruleset(self.rendered.replace("ct original proto-dst", "th dport"))
        self.assertIn(
            "the lan on a port translated from an unlisted one",
            inbound_findings(translated),
        )

    def test_the_host_answers_the_scope_only_on_dhcp(self) -> None:
        def to_host(dport: int, **fields: Any) -> Packet:
            return Packet(
                iif=ROLE_BRIDGE,
                saddr=ROLE_MEMBER,
                daddr="192.168.1.2",
                dport=dport,
                **fields,
            )

        for label, packet in {
            "ssh": to_host(22),
            "sso through host-gateway": to_host(443),
            "dns on the host": to_host(DNS_PORT, proto="udp"),
            "ipv6 on a scope bridge": Packet(
                iif="agentbr0", family="ipv6", proto="udp", dport=DNS_PORT
            ),
            "ipv6 dhcp port on a scope bridge": Packet(
                iif="agentbr0", family="ipv6", proto="udp", dport=67
            ),
            "a source outside the scope on a scope bridge": Packet(
                iif=ROLE_BRIDGE, saddr=LAN_CLIENT, daddr="192.168.1.2", dport=22
            ),
            "anything through the tunnel": Packet(
                iif=TUNNEL, saddr=INTERNET, daddr="10.150.20.30", dport=22
            ),
        }.items():
            with self.subTest(label):
                self.assertTrue(self.ruleset.dropped("input", packet))
        for label, packet in {
            "dhcp": to_host(67, proto="udp"),
            "dhcp discover without an address": Packet(
                iif=ROLE_BRIDGE,
                saddr=UNADDRESSED,
                daddr="255.255.255.255",
                proto="udp",
                dport=67,
            ),
            "a reply": to_host(40000, direction="reply", state="established"),
            "ipv6 from the uplink": Packet(iif=UPLINK, family="ipv6", dport=22),
            "the lan": Packet(
                iif=UPLINK, saddr=LAN_CLIENT, daddr="192.168.1.2", dport=22
            ),
        }.items():
            with self.subTest(label):
                self.assertFalse(self.ruleset.dropped("input", packet))

    def test_the_host_check_catches_an_ipv6_input_path(self) -> None:
        source = read_text(TEMPLATE).replace(
            "    ip saddr @scope_v4 drop\n    iifname @scope_ifaces drop\n{% endif %}\n  }",
            "    ip saddr @scope_v4 drop\n{% endif %}\n  }",
        )
        self.assertNotEqual(read_text(TEMPLATE), source)
        ruleset = Ruleset(render(source=source))
        for packet in (
            Packet(iif="agentbr0", family="ipv6", proto="udp", dport=DNS_PORT),
            Packet(iif=ROLE_BRIDGE, saddr=LAN_CLIENT, daddr="192.168.1.2", dport=22),
        ):
            with self.subTest(packet=packet):
                self.assertFalse(ruleset.dropped("input", packet))

    def test_a_spoofed_scope_source_is_dropped_before_routing(self) -> None:
        self.assertEqual([], spoof_findings(self.ruleset))

    def test_the_spoof_check_catches_a_missing_source_drop(self) -> None:
        source = read_text(TEMPLATE).replace(
            "    iifname @scope_ifaces ip saddr != @scope_v4 ip saddr != 0.0.0.0 drop\n",
            "",
        )
        self.assertNotEqual(read_text(TEMPLATE), source)
        self.assertEqual(
            [
                "an internet source on dhcp",
                "an internet source routed onward",
                "a second-home source on a scope bridge",
            ],
            spoof_findings(Ruleset(render(source=source))),
        )

    def test_scope_ipv6_is_dropped_on_scope_bridges_only(self) -> None:
        self.assertEqual([], ipv6_findings())

    def test_the_ipv6_check_catches_a_host_wide_and_a_flag_gated_drop(self) -> None:
        drops = (
            "    meta nfproto ipv6 iifname @scope_ifaces drop\n"
            "    meta nfproto ipv6 oifname @scope_ifaces drop\n"
        )
        template = read_text(TEMPLATE)
        for label, source in {
            "host wide": template.replace(
                drops, "    meta nfproto ipv6 drop\n" + drops
            ),
            "flag gated": template.replace(
                drops, "{% if NETWORK_IPV6_ENABLED %}\n" + drops + "{% endif %}\n"
            ),
        }.items():
            with self.subTest(label):
                self.assertNotEqual(template, source)
                self.assertTrue(ipv6_findings(source))

    def test_scope_dns_is_rewritten_to_the_provider_before_docker_nat(self) -> None:
        self.assertLess(self.ruleset.priority("prerouting_nat"), PRIORITIES["dstnat"])
        for proto in ("udp", "tcp"):
            query = Packet(
                iif=ROLE_BRIDGE,
                saddr=ROLE_MEMBER,
                daddr="9.9.9.9",
                proto=proto,
                dport=DNS_PORT,
            )
            with self.subTest(proto=proto):
                self.assertEqual(
                    ("dnat", "ip", "to", PLANNED["dns"][0]),
                    self.ruleset.verdict("prerouting_nat", query),
                )
        for label, packet in {
            "a query to the provider": Packet(
                iif=ROLE_BRIDGE,
                saddr=ROLE_MEMBER,
                daddr=PLANNED["dns"][1],
                proto="udp",
                dport=DNS_PORT,
            ),
            "a query from outside the scope": Packet(
                iif=UPLINK,
                saddr=LAN_CLIENT,
                daddr="9.9.9.9",
                proto="udp",
                dport=DNS_PORT,
            ),
        }.items():
            with self.subTest(label):
                self.assertIsNone(self.ruleset.verdict("prerouting_nat", packet))

    def test_forwards_are_translated_only_from_the_tunnel(self) -> None:
        packet = Packet(
            iif=TUNNEL, saddr=INTERNET, daddr="10.150.20.30", proto="udp", dport=6881
        )
        self.assertEqual(
            ("dnat", "ip", "to", f"{BRIDGE_MEMBER}:6891"),
            self.ruleset.verdict("prerouting_nat", packet),
        )
        self.assertIsNone(
            self.ruleset.verdict(
                "prerouting_nat",
                Packet(iif=UPLINK, saddr=INTERNET, proto="udp", dport=6881),
            )
        )

    def test_scope_is_masqueraded_only_where_it_may_leave(self) -> None:
        masqueraded = {
            "the tunnel": _outbound(INTERNET, TUNNEL),
            "a mesh entry": _outbound(CENTRAL, "wg0", dport=4000),
            "a lan_egress triple": _outbound(LAN_TARGET, UPLINK, dport=8123),
        }
        for label, packet in masqueraded.items():
            with self.subTest(label):
                self.assertEqual(
                    ("masquerade",), self.ruleset.verdict("postrouting_nat", packet)
                )
        for label, packet in {
            "the uplink": _outbound(INTERNET, UPLINK),
            "another scope subnet": _outbound(BRIDGE_MEMBER, "agentbr0"),
        }.items():
            with self.subTest(label):
                self.assertIsNone(self.ruleset.verdict("postrouting_nat", packet))

    def test_an_empty_scope_still_closes_the_tunnel_inbound(self) -> None:
        ruleset = Ruleset(render(UNSCOPED))
        for chain in ("input", "forward"):
            with self.subTest(chain=chain):
                self.assertTrue(
                    ruleset.dropped(chain, Packet(iif=TUNNEL, saddr=INTERNET, dport=22))
                )
                self.assertFalse(ruleset.dropped(chain, _outbound(INTERNET, UPLINK)))
                self.assertFalse(
                    ruleset.dropped(chain, Packet(iif="agentbr0", family="ipv6"))
                )
        self.assertEqual({"input", "forward"}, set(ruleset.chains))

    def test_the_rules_match_interfaces_by_name(self) -> None:
        tokens = re.findall(r"\b(iif|oif|iifname|oifname)\b", self.rendered)
        self.assertTrue(tokens)
        self.assertEqual({"iifname", "oifname"}, set(tokens))


if __name__ == "__main__":
    unittest.main()
