from __future__ import annotations

import re
import unittest
from ipaddress import ip_address, ip_network

from jinja2.nativetypes import NativeEnvironment

from tests.utils.nginx_access import SOURCES, classes_lookup, render
from utils import PROJECT_ROOT
from utils.access.classes import operator_sources
from utils.access.edge import DEFAULTS_FILE
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.meta.port_bands import NETWORKS_FILE

TEMPLATE = "roles/sys-svc-webserver-core/templates/access.conf.j2"
ACCESS_VARS = load_yaml_any(str(DEFAULTS_FILE))
LOOPBACK_IPV4 = load_yaml_any(str(NETWORKS_FILE))["NETWORK_LOOPBACK_IPV4"]
ONION_PORT = 16599
WEB_PORT = 443
BACKEND = "10.208.0.1"
LOOPBACK = "127.0.0.1"
GWBRIDGE = "172.18.0.0/16"
EDGE_ON_GWBRIDGE = "172.18.0.3"
EDGE_ON_OVERLAY = "10.0.1.2"
OFFICE = operator_sources({"office": "10.208.0.0/16"})
CLASSES = {
    "public": ["any"],
    "internal": ["mesh", "docker"],
    "administrator": ["any"],
    "lan_only": ["lan"],
    "office_only": ["office"],
    "onion": ["tor"],
}
_BLOCK = re.compile(r"(geo|map) (?:(\"[^\"]+\"|\S+) )?\$(\w+) \{(.*?)\n\}", re.DOTALL)


def onion_vars(swarm: bool, listen: str | None = None) -> tuple[str, list[str]]:
    """
    Args:
        swarm: whether the deploy runs in swarm.
        listen: a replacement expression for ACCESS_ONION_LISTEN.
    """
    environment = NativeEnvironment()
    environment.filters["bool"] = bool
    play = {
        "IS_SWARM_MODE": swarm,
        "ACCESS_ONION_PORT": ONION_PORT,
        "NETWORK_TOR_HS_BACKEND_HOST": BACKEND,
        "NETWORK_LOOPBACK_IPV4": LOOPBACK_IPV4,
        "ACCESS_GWBRIDGE_SUBNETS": [GWBRIDGE],
    }
    return (
        str(
            environment.from_string(
                listen or ACCESS_VARS["ACCESS_ONION_LISTEN"]
            ).render(**play)
        ),
        environment.from_string(ACCESS_VARS["ACCESS_ONION_ARRIVALS"]).render(**play),
    )


def reachable_only_from_the_node(listen: str, arrivals: list[str]) -> bool:
    """
    Args:
        listen: ACCESS_ONION_LISTEN.
        arrivals: ACCESS_ONION_ARRIVALS.

    Returns:
        Whether the listener binds loopback and counts only loopback as onion.
    """
    host = listen.rsplit(":", 1)[0]
    return ip_address(host).is_loopback and all(
        ip_network(cidr).subnet_of(ip_network("127.0.0.0/8")) for cidr in arrivals
    )


def rendered(
    overrides=None,
    onion_enabled=True,
    arrivals=(f"{LOOPBACK}/32",),
    play_onion_enabled=None,
) -> str:
    """
    Args:
        overrides: template path mapped to replacement text.
        onion_enabled: ``ACCESS_ONION_ENABLED`` of the edge host.
        arrivals: ``ACCESS_ONION_ARRIVALS`` of the edge host.
        play_onion_enabled: ``ACCESS_ONION_ENABLED`` of the play host, the
            edge's value when None.
    """
    sources = {**SOURCES, **OFFICE}
    answers = classes_lookup(CLASSES, sources)

    def lookup(kind, *_args, **_kwargs):
        assert kind == "access_classes", kind
        return answers

    edge = {
        "ACCESS_ONION_ENABLED": onion_enabled,
        "ACCESS_ONION_PORT": ONION_PORT,
        "ACCESS_ONION_ARRIVALS": list(arrivals),
    }
    own = onion_enabled if play_onion_enabled is None else play_onion_enabled
    return render(
        TEMPLATE,
        lookup,
        overrides,
        ACCESS_EDGE_HOST="edge-1",
        hostvars={"edge-1": edge},
        ACCESS_ONION_ENABLED=own,
        ACCESS_ONION_PORT=ONION_PORT,
        ACCESS_ONION_ARRIVALS=[] if own != onion_enabled else list(arrivals),
    )


def entries(body: str) -> list[tuple[str, str]]:
    return [
        tuple(line.strip().rstrip(";").rsplit(None, 1))
        for line in body.strip().splitlines()
        if line.strip()
    ]


def blocks(text: str) -> dict[str, tuple[str, str, list[tuple[str, str]]]]:
    return {
        name: (kind, source, entries(body))
        for kind, source, name, body in _BLOCK.findall(text)
    }


def geo_value(body: list[tuple[str, str]], address: str) -> str:
    target = ip_address(address)
    default, best = "", None
    for key, value in body:
        if key == "default":
            default = value
            continue
        network = ip_network(key)
        if (
            network.version == target.version
            and target in network
            and (best is None or network.prefixlen > best[0])
        ):
            best = (network.prefixlen, value)
    return default if best is None else best[1]


def map_value(body: list[tuple[str, str]], key: str) -> str:
    default = ""
    for quoted, value in body:
        pattern = quoted.strip('"')
        if pattern == "default":
            default = value
        elif pattern == key or (
            pattern.startswith("~") and re.search(pattern[1:], key)
        ):
            return value
    return default


def classify(
    text: str, klass: str, address: str, port: int, local: str = LOOPBACK
) -> int:
    """
    Args:
        text: the rendered ``access.conf``.
        klass: the class name.
        address: the client address.
        port: the local port the request arrived on.
        local: the local address the request arrived on.

    Returns:
        What the edge assigns ``$access_<klass>``.
    """
    found = blocks(text)
    arrival = geo_value(found["edge_onion_arrival"][2], local)
    onion = map_value(found["edge_onion_listener"][2], f"{port}:{arrival}")
    source = geo_value(found[f"edge_source_{klass}"][2], address)
    return int(map_value(found[f"access_{klass}"][2], f"{onion}:{source}"))


class TestAccessGeo(unittest.TestCase):
    def test_each_class_renders_one_geo(self) -> None:
        text = rendered()
        names = {name for name, (kind, _, _) in blocks(text).items() if kind == "geo"}
        self.assertEqual(
            names, {"edge_onion_arrival"} | {f"edge_source_{name}" for name in CLASSES}
        )
        self.assertEqual(classify(text, "public", "203.0.113.7", WEB_PORT), 1)
        self.assertEqual(classify(text, "internal", "203.0.113.7", WEB_PORT), 0)
        self.assertEqual(classify(text, "internal", "10.100.4.2", WEB_PORT), 1)
        self.assertEqual(classify(text, "internal", "192.168.101.3", WEB_PORT), 1)
        self.assertEqual(classify(text, "office_only", "10.208.9.9", WEB_PORT), 1)

    def test_lan_and_docker_never_admit_an_onion_visitor(self) -> None:
        text = rendered()
        for name in ("internal", "lan_only", "office_only"):
            for address in (BACKEND, "172.18.0.1", "127.0.0.1"):
                with self.subTest(name=name, address=address):
                    self.assertEqual(classify(text, name, address, ONION_PORT), 0)

    def test_the_onion_check_catches_a_missing_listener_map(self) -> None:
        source = read_text(str(PROJECT_ROOT / TEMPLATE))
        broken = source.replace('"{{ access_edge.ACCESS_ONION_PORT }}:1" 1;', "")
        self.assertNotEqual(broken, source)
        self.assertEqual(
            classify(rendered({TEMPLATE: broken}), "internal", BACKEND, ONION_PORT), 1
        )

    def test_any_admits_the_onion_sibling(self) -> None:
        text = rendered()
        self.assertEqual(classify(text, "public", BACKEND, ONION_PORT), 1)
        self.assertEqual(classify(text, "onion", BACKEND, ONION_PORT), 1)
        self.assertEqual(classify(text, "onion", "10.100.4.2", WEB_PORT), 0)

    def test_only_the_tor_arrival_address_counts_as_onion(self) -> None:
        swarm = rendered(arrivals=(GWBRIDGE,))
        self.assertEqual(
            classify(swarm, "onion", "172.18.0.1", ONION_PORT, EDGE_ON_GWBRIDGE), 1
        )
        for local in (EDGE_ON_OVERLAY, "172.17.0.1"):
            with self.subTest(local=local):
                self.assertEqual(
                    classify(swarm, "onion", "10.0.1.9", ONION_PORT, local), 0
                )
                self.assertEqual(
                    classify(swarm, "office_only", "10.208.9.9", ONION_PORT, local), 1
                )

    def test_the_arrival_check_catches_a_port_only_listener(self) -> None:
        source = read_text(str(PROJECT_ROOT / TEMPLATE))
        broken = source.replace(
            "  default 0;\n{% if access_edge.ACCESS_ONION_ENABLED",
            "  default 1;\n{% if access_edge.ACCESS_ONION_ENABLED",
            1,
        )
        self.assertNotEqual(broken, source)
        swarm = rendered({TEMPLATE: broken}, arrivals=(GWBRIDGE,))
        self.assertEqual(
            classify(swarm, "onion", "10.0.1.9", ONION_PORT, EDGE_ON_OVERLAY), 1
        )

    def test_the_compose_listener_is_loopback_only(self) -> None:
        self.assertTrue(reachable_only_from_the_node(*onion_vars(swarm=False)))
        _, arrivals = onion_vars(swarm=True)
        self.assertEqual(arrivals, [GWBRIDGE])

    def test_the_loopback_check_catches_a_bridge_listener(self) -> None:
        broken = ACCESS_VARS["ACCESS_ONION_LISTEN"].replace(
            "NETWORK_LOOPBACK_IPV4 ~ ':'", "NETWORK_TOR_HS_BACKEND_HOST ~ ':'"
        )
        self.assertNotEqual(broken, ACCESS_VARS["ACCESS_ONION_LISTEN"])
        self.assertFalse(reachable_only_from_the_node(*onion_vars(False, broken)))

    def test_without_tor_no_port_counts_as_onion(self) -> None:
        text = rendered(onion_enabled=False)
        self.assertEqual(classify(text, "internal", BACKEND, ONION_PORT), 1)
        self.assertEqual(classify(text, "onion", BACKEND, ONION_PORT), 0)

    def test_a_play_host_cannot_turn_the_edge_listener_off(self) -> None:
        text = rendered(play_onion_enabled=False)
        self.assertEqual(classify(text, "internal", BACKEND, ONION_PORT), 0)
        self.assertEqual(classify(text, "onion", BACKEND, ONION_PORT), 1)
        quiet_edge = rendered(onion_enabled=False, play_onion_enabled=True)
        self.assertEqual(classify(quiet_edge, "onion", BACKEND, ONION_PORT), 0)


if __name__ == "__main__":
    unittest.main()
