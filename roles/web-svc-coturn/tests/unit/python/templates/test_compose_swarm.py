"""A client reaches coturn from outside the host in swarm mode.

``docker stack deploy`` ignores ``network_mode``, so a stack that asks for the
host network ends up on an overlay with no port open. The real
``compose.yml.j2`` is rendered with the real ``container_ports`` lookup over the
role's own ``meta/services.yml``, and the ports it publishes are compared with
the ports the rendered command makes coturn listen and relay on.
"""

from __future__ import annotations

import re
import unittest
import unittest.mock as mock
from typing import Any

from plugins.lookup.container_ports import LookupModule
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from .test_compose_addresses import ROLE, STUBBED, render

APPLICATION = "web-svc-coturn"
SERVICES = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))
PORTS = SERVICES["coturn"]["ports"]["public"]


def _published_ports(mode: str, *terms: Any) -> str:
    """
    Args:
        mode: ``DEPLOYMENT_MODE``.
        terms: the terms the template passes to ``container_ports``.
    """
    plugin = LookupModule()
    plugin._loader = mock.MagicMock()
    applications = {APPLICATION: {"services": SERVICES}}
    with mock.patch("plugins.lookup.container_ports.lookup_loader") as loader:
        loader.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [applications])
        return plugin.run(
            list(terms),
            variables={"application_id": APPLICATION, "DEPLOYMENT_MODE": mode},
        )[0]


def coturn_service(mode: str, **stubs: Any) -> tuple[dict, list[dict]]:
    """
    Args:
        mode: ``DEPLOYMENT_MODE``.
        stubs: role variables that replace their stubbed value.

    Returns:
        The rendered ``coturn`` service and the arguments of every
        ``container_networks`` call the template makes.
    """
    asked: list[dict] = []

    def lookup(name: str, *terms: Any, **kwargs: Any) -> str:
        if name == "container_ports":
            return _published_ports(mode, *terms)
        if name == "container_networks":
            asked.append(kwargs)
        return ""

    rendered = render(mode=mode, lookup=lookup, **stubs)
    return load_yaml_str(rendered)["services"]["coturn"], asked


def _option(service: dict, name: str) -> int:
    return int(re.search(rf"--{name}=(\d+)", service["command"]).group(1))


def _open(service: dict) -> dict[str, set[int]]:
    """Returns:
    The host ports each transport publishes in host mode, by transport.
    """
    found: dict[str, set[int]] = {"tcp": set(), "udp": set()}
    for port in service["ports"]:
        assert port["mode"] == "host"
        assert port["target"] == port["published"]
        found[port["protocol"]].add(port["published"])
    return found


class TestSwarmPublishesWhatCoturnServes(unittest.TestCase):
    def test_no_host_network_is_asked_for(self) -> None:
        service, _ = coturn_service("swarm")
        self.assertNotIn(
            "network_mode", service, "docker stack deploy ignores it without a word"
        )

    def test_clients_reach_every_listener(self) -> None:
        service, _ = coturn_service("swarm")
        published = _open(service)
        listener = _option(service, "listening-port")
        self.assertIn(listener, published["udp"])
        self.assertIn(listener, published["tcp"])
        self.assertIn(_option(service, "tls-listening-port"), published["tcp"])

    def test_without_tls_its_port_stays_closed(self) -> None:
        service, _ = coturn_service("swarm", COTURN_TLS_ENABLED=False)
        self.assertEqual(_open(service)["tcp"], {_option(service, "listening-port")})

    def test_every_relay_port_coturn_hands_out_is_published(self) -> None:
        for quota in (1, 40, STUBBED["COTURN_TOTAL_QUOTA"]):
            with self.subTest(quota=quota):
                service, _ = coturn_service("swarm", COTURN_TOTAL_QUOTA=quota)
                relayed = set(
                    range(
                        _option(service, "min-port"), _option(service, "max-port") + 1
                    )
                )
                self.assertEqual(
                    _open(service)["udp"] - {_option(service, "listening-port")},
                    relayed,
                )
                self.assertEqual(
                    len(relayed), quota, "every allocation of the quota gets a port"
                )

    def test_a_quota_above_the_range_stops_at_its_end(self) -> None:
        service, _ = coturn_service("swarm", COTURN_TOTAL_QUOTA=30000)
        self.assertEqual(_option(service, "max-port"), PORTS["relay"]["end"])
        self.assertIn(PORTS["relay"]["end"], _open(service)["udp"])


class TestComposeKeepsItsWay(unittest.TestCase):
    def test_the_host_network_carries_the_whole_range(self) -> None:
        service, asked = coturn_service("compose")
        self.assertEqual(service["network_mode"], "host")
        self.assertNotIn("ports", service)
        self.assertEqual(_option(service, "max-port"), PORTS["relay"]["end"])
        self.assertFalse(any(call.get("media") for call in asked))


if __name__ == "__main__":
    unittest.main()
