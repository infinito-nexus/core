from __future__ import annotations

import unittest

from utils.networks.wireguard_provider_check import ProfileCheck, gateway_findings

OWN = "agent"


def _container(**networks: dict) -> dict:
    return {"Name": "/agent-app", "NetworkSettings": {"Networks": networks}}


def _gateway(priority: int | None) -> dict:
    settings: dict = {"Gateway": "192.168.200.1"}
    if priority is not None:
        settings["GwPriority"] = priority
    return settings


class TestGatewayFindings(unittest.TestCase):
    def test_a_container_pinned_to_its_scope_network_passes(self) -> None:
        for label, container in {
            "own network only": _container(agent=_gateway(100)),
            "shared network below": _container(agent=_gateway(100), db=_gateway(0)),
            "internal network": _container(
                agent=_gateway(100), backend={"Gateway": "", "GwPriority": 500}
            ),
        }.items():
            with self.subTest(label):
                self.assertEqual([], gateway_findings([container], [OWN]))
        self.assertEqual([], gateway_findings(None, [OWN]))

    def test_a_shared_network_that_may_win_the_route_is_named(self) -> None:
        for label, container in {
            "equal priority": _container(agent=_gateway(100), db=_gateway(100)),
            "higher priority": _container(agent=_gateway(0), db=_gateway(1)),
            "no priority reported": _container(agent=_gateway(100), db=_gateway(None)),
            "not on its scope network": _container(db=_gateway(0)),
        }.items():
            with self.subTest(label):
                found = gateway_findings([container], [OWN])
                self.assertEqual(1, len(found))
                self.assertIn("agent-app", found[0])
                self.assertIn("db", found[0])


class TestProfileCheck(unittest.TestCase):
    def test_each_refusal_names_its_path(self) -> None:
        check = ProfileCheck()
        check.port(70000, "p.port")
        check.protocol("sctp", "p.protocol")
        check.network("10.0.0.1/24", "p.subnet")
        check.key("short", "p.key", required=True)
        self.assertEqual(
            ["p.port", "p.protocol", "p.subnet", "p.key"],
            [line.split(" ", 1)[0] for line in check.found],
        )

    def test_valid_values_are_not_refused(self) -> None:
        check = ProfileCheck()
        check.port(51820, "p.port")
        check.protocol("udp", "p.protocol")
        check.network("10.0.0.0/24", "p.subnet")
        check.key("A" * 43 + "=", "p.key", required=True)
        check.host("vpn.example.org", "p.host")
        self.assertEqual([], check.found)


if __name__ == "__main__":
    unittest.main()
