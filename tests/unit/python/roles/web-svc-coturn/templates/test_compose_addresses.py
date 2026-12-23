"""coturn pins its addresses only on host networking in compose mode, and only addresses the host owns.

Pinned, coturn listens on ``networks.internet.ip4``, on loopback for the
healthcheck and on ``networks.internet.ip6``, and relays on
``networks.internet.ip4`` instead of on whichever Docker bridge address the
allocation happens to land on. coturn exits when it cannot bind a listening
address, and a pinned coturn stops answering on every address it was not
given. So the command is pinned only when the host carries ip4 and either
carries ip6 as written or ip6 is unset (empty or the ``defaults_networks``
placeholder); any other host keeps the unpinned command the role rendered
before, instead of losing its IPv6 listener or failing to bind.

The real ``vars/main.yml`` is resolved by Ansible's templar and the real
``compose.yml.j2`` is rendered with the role's lookups stubbed, so a broken
ownership check or a gate that leaks into bridge or swarm mode fails here.
"""

from __future__ import annotations

import functools
import ipaddress
import re
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.filter.core import to_bool
from ansible.template import Templar
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from tests.utils.templating import bind_any
from utils.cache.files import read_text
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/web-svc-coturn"
TEMPLATE = ROLE / ROLE_FILE_TEMPL_COMPOSE
VARS = ROLE / ROLE_FILE_VARS_MAIN
NETWORK_CIDR_VARS = (
    "NETWORK_LOOPBACK_CIDR",
    "NETWORK_LOOPBACK_IPV6_CIDR",
    "NETWORK_PRIVATE_CIDRS",
    "NETWORK_INTERNAL_CIDRS",
    "NETWORK_INTERNAL_IPV6_CIDRS",
    "NETWORK_SPECIAL_PURPOSE_CIDRS",
    "NETWORK_NON_PUBLIC_CIDRS",
)

IP4 = "198.51.100.7"
IP6 = "2001:db8:1::2"
FOREIGN_IP4 = "203.0.113.7"
FOREIGN_IP6 = "2001:db8:ffff::9"
LOOPBACK = "127.0.0.1"

OWNED = {
    "all_ipv4_addresses": [IP4, "172.17.0.1", "192.168.101.1"],
    "all_ipv6_addresses": [IP6, "fe80::1"],
}

RESOLVED = (
    "COTURN_LOOPBACK_IP",
    "COTURN_RELAY_IP",
    "COTURN_IP6_UNSET",
    "COTURN_ADDRESSES_PINNED",
    "COTURN_LISTENING_IPS",
    "COTURN_DENIED_PEER_RANGES",
)

STUBBED = {
    "application_id": "web-svc-coturn",
    "entity_name": "coturn",
    "COTURN_CONTAINER": "coturn",
    "COTURN_USER_AUTH_ENABLED": False,
    "COTURN_TOTAL_QUOTA": 2000,
    "COTURN_STUN_TURN_PORT": 3481,
    "COTURN_STUN_TURN_PORT_TLS": 5351,
    "COTURN_RELAY_PORT_START": 20000,
    "COTURN_RELAY_PORT_END": 39999,
    "COTURN_TLS_ENABLED": True,
    "COTURN_TLS_CERT_PATH": "/etc/coturn/cert.pem",
    "COTURN_TLS_KEY_PATH": "/etc/coturn/key.pem",
    "DOCKER_BIND_HOST": LOOPBACK,
}

INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
}

_HEALTHCHECK = re.compile(r"turnutils_stunclient -p \d+ (\S+) \|\| nc -z (\S+) \d+")


@functools.cache
def _network_vars() -> dict:
    """
    Returns:
        The variables of ``group_vars/all/08_networks.yml``, loaded once and
        never mutated.
    """
    return DataLoader().load_from_file(
        str(PROJECT_ROOT / "group_vars/all/08_networks.yml"), trusted_as_template=True
    )


def _network_defaults() -> dict:
    """
    Returns:
        The ``defaults_networks`` of ``group_vars/all/08_networks.yml``.
    """
    return _network_vars()["defaults_networks"]


def render(
    *,
    ip4: str = IP4,
    ip6: str = IP6,
    facts: dict | None = None,
    mode: str = "compose",
    network: str = "host",
    peers: tuple[str, ...] = (),
    dual: bool = False,
) -> str:
    """The coturn compose file for one deployment.

    Args:
        ip4: ``networks.internet.ip4``.
        ip6: ``networks.internet.ip6``.
        facts: the host's ``ansible_facts``; ``None`` means a host owning ``OWNED``.
        mode: ``DEPLOYMENT_MODE``.
        network: ``services.coturn.network_mode``.
        peers: what ``lookup('turn_peers')`` returns.
        dual: whether the role network is dual-stack.
    """
    inputs = {
        "networks": {"internet": {"ip4": ip4, "ip6": ip6, "dns": ""}},
        "defaults_networks": _network_defaults(),
        "ansible_facts": OWNED if facts is None else facts,
        "DEPLOYMENT_MODE": mode,
        "IS_COMPOSE_MODE": mode == "compose",
        "COTURN_NETWORK_MODE": network,
        "COTURN_ALLOWED_PEER_IPS": list(peers),
    }
    declared = DataLoader().load_from_file(str(VARS), trusted_as_template=True)
    networks = {name: _network_vars()[name] for name in NETWORK_CIDR_VARS}
    templar = Templar(loader=DataLoader(), variables={**networks, **declared, **inputs})
    values = {name: templar.template(declared[name]) for name in RESOLVED}

    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        loader=DictLoader(INCLUDES),
    )
    env.filters["bool"] = to_bool
    env.globals["lookup"] = lambda *_args, **_kwargs: ""
    env.globals["query"] = lambda name, *terms, **options: {"bind_any": bind_any(dual)}[
        name
    ](*terms, **options)
    return env.from_string(read_text(str(TEMPLATE))).render(
        **STUBBED, **inputs, **values
    )


def listening(rendered: str) -> list[str]:
    return re.findall(r"--listening-ip=(\S+)", rendered)


def relay(rendered: str) -> list[str]:
    return re.findall(r"--relay-ip=(\S+)", rendered)


def external(rendered: str) -> list[str]:
    return re.findall(r"--external-ip=(\S+)", rendered)


def denied(
    rendered: str,
) -> list[tuple[ipaddress.IPv4Address | ipaddress.IPv6Address, ...]]:
    return [
        tuple(ipaddress.ip_address(bound) for bound in found.split("-"))
        for found in re.findall(r"--denied-peer-ip=(\S+)", rendered)
    ]


def is_denied(rendered: str, peer: str) -> bool:
    address = ipaddress.ip_address(peer)
    return any(
        first.version == address.version and first <= address <= last
        for first, last in denied(rendered)
    )


class TestPeersOutsideTheInternetAreDenied(unittest.TestCase):
    def test_every_non_public_range_is_denied(self) -> None:
        rendered = render()
        for peer in (
            "0.0.0.1",
            "10.192.3.4",
            "100.64.0.1",
            "127.0.0.1",
            "169.254.169.254",
            "172.17.0.1",
            "192.168.1.1",
            "::1",
            "::ffff:127.0.0.1",
            "64:ff9b::a00:1",
            "fd12:3456:789a::1",
            "fe80::1",
        ):
            with self.subTest(peer=peer):
                self.assertTrue(is_denied(rendered, peer))

    def test_public_peers_stay_reachable(self) -> None:
        rendered = render()
        for peer in ("198.51.100.20", "2606:4700:4700::1111"):
            with self.subTest(peer=peer):
                self.assertFalse(is_denied(rendered, peer))

    def test_every_mode_carries_the_denylist(self) -> None:
        for mode, network in (
            ("compose", "host"),
            ("compose", "bridge"),
            ("swarm", "host"),
        ):
            with self.subTest(mode=mode, network=network):
                self.assertTrue(
                    is_denied(render(mode=mode, network=network), "10.0.0.1")
                )


class TestDeclaredMediaPeersAreAllowed(unittest.TestCase):
    def test_no_peer_is_allowed_by_default(self) -> None:
        self.assertEqual(re.findall(r"--allowed-peer-ip=(\S+)", render()), [])

    def test_each_declared_peer_is_allowed_alone(self) -> None:
        rendered = render(peers=("192.168.41.250",))
        self.assertEqual(
            re.findall(r"--allowed-peer-ip=(\S+)", rendered), ["192.168.41.250"]
        )
        self.assertTrue(is_denied(rendered, "192.168.41.11"))

    def test_tcp_relay_is_off(self) -> None:
        self.assertIn(
            "--no-tcp-relay",
            render(peers=("192.168.41.250",)).split(),
            "an allowed media peer must not expose its TCP control ports "
            "through an RFC 6062 relay",
        )


class TestOwnedAddressesArePinned(unittest.TestCase):
    def test_listeners_cover_ip4_loopback_and_ip6(self) -> None:
        self.assertEqual(listening(render()), [IP4, LOOPBACK, IP6])

    def test_relays_stay_on_ip4(self) -> None:
        self.assertEqual(
            relay(render()),
            [IP4],
            "without the pin coturn may place a relay on a Docker bridge "
            "address and still announce the external IP for it",
        )

    def test_the_healthcheck_probes_a_pinned_listener(self) -> None:
        rendered = render()
        probed = _HEALTHCHECK.search(rendered)
        self.assertIsNotNone(probed, "the healthcheck command changed shape")
        for address in probed.groups():
            self.assertIn(
                address,
                listening(rendered),
                "a pinned coturn answers only on its listening addresses, so a "
                "probe aimed elsewhere marks a healthy server unhealthy",
            )


class TestAnUnsetIpv6IsLeftOut(unittest.TestCase):
    def test_the_placeholder_is_left_out(self) -> None:
        rendered = render(ip6=_network_defaults()["internet"]["ip6"])
        self.assertEqual(
            (listening(rendered), relay(rendered)), ([IP4, LOOPBACK], [IP4])
        )

    def test_an_empty_ipv6_is_left_out(self) -> None:
        rendered = render(ip6="")
        self.assertEqual(
            (listening(rendered), relay(rendered)), ([IP4, LOOPBACK], [IP4])
        )

    def test_an_unset_ipv6_is_never_advertised(self) -> None:
        for ip6 in ("", _network_defaults()["internet"]["ip6"]):
            with self.subTest(ip6=ip6):
                self.assertEqual(
                    external(render(ip6=ip6)),
                    [IP4],
                    "clients that get loopback as a relay candidate try to reach "
                    "their own host",
                )

    def test_a_set_ipv6_is_advertised(self) -> None:
        self.assertEqual(external(render()), [IP4, IP6])


class TestAddressesTheHostLacksKeepTheUnpinnedCommand(unittest.TestCase):
    def test_a_foreign_ipv6(self) -> None:
        rendered = render(ip6=FOREIGN_IP6)
        self.assertEqual(
            (listening(rendered), relay(rendered)),
            ([], []),
            "pinning ip4 alone would drop the IPv6 listener the unpinned "
            "command still had",
        )

    def test_an_ipv6_written_unlike_the_interface_lists_it(self) -> None:
        rendered = render(ip6=IP6.upper())
        self.assertEqual((listening(rendered), relay(rendered)), ([], []))

    def test_a_foreign_ipv4_keeps_the_unpinned_command(self) -> None:
        rendered = render(ip4=FOREIGN_IP4)
        self.assertEqual(
            (listening(rendered), relay(rendered)),
            ([], []),
            "a 1:1-NAT host carries its public IPv4 nowhere, so pinning it "
            "stops coturn from binding at all",
        )

    def test_a_host_without_address_facts_keeps_the_unpinned_command(self) -> None:
        rendered = render(facts={})
        self.assertEqual((listening(rendered), relay(rendered)), ([], []))


class TestTheHealthPageFollowsTheRoleNetwork(unittest.TestCase):
    def test_nginx_listens_on_every_family_of_the_network(self) -> None:
        for dual, expected in ((False, ["80"]), (True, ["80", "[::]:80"])):
            with self.subTest(dual=dual):
                self.assertEqual(
                    re.findall(r"\blisten (\S+);", render(dual=dual)), expected
                )


class TestOtherModesAreUnchanged(unittest.TestCase):
    def test_bridge_and_swarm_never_pin(self) -> None:
        for mode, network in (
            ("compose", "bridge"),
            ("swarm", "host"),
            ("swarm", "bridge"),
        ):
            with self.subTest(mode=mode, network=network):
                rendered = render(mode=mode, network=network)
                self.assertEqual((listening(rendered), relay(rendered)), ([], []))


if __name__ == "__main__":
    unittest.main()
