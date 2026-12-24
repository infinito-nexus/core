from __future__ import annotations

import unittest
from typing import Any

from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import MANAGED_LABEL, MANAGER
from utils.kubernetes.policy import NAMESPACE_LABEL, Attached, network_policies

ROLE = "svc-db-x"
ENTRY = "svc-entry"
NODE = "192.0.2.10/32"
CLOSED = ("192.0.2.10", "10.42.0.1", "10.42.0.0/16", "fe80::1", "2001:db8::1")


def _on(
    *networks: str,
    ports: tuple[tuple[int, str], ...] = (),
    proxied: tuple[tuple[int, str], ...] = (),
    public: tuple[tuple[int, str], ...] = (),
) -> Attached:
    return Attached(frozenset(networks), ports, proxied, public)


def _policies(
    services: dict[str, Attached], consumers: tuple[str, ...] = (), role: str = ROLE
) -> dict[str, dict[str, Any]]:
    return {
        item["metadata"]["name"]: item["spec"]
        for item in network_policies(role, services, consumers, ENTRY, CLOSED)
    }


def _names(selector: dict[str, Any]) -> list[str]:
    (expression,) = selector["matchExpressions"]
    return expression["values"]


def _openings(spec: dict[str, Any]) -> list[tuple[list[str], list[int]]]:
    openings = []
    for rule in spec["ingress"]:
        (source,) = rule["from"]
        selector = source["namespaceSelector"]
        assert selector["matchExpressions"][0]["key"] == NAMESPACE_LABEL
        openings.append((_names(selector), [item["port"] for item in rule["ports"]]))
    return openings


class TestNetworkPolicies(unittest.TestCase):
    def test_a_role_nobody_uses_is_closed(self) -> None:
        policies = _policies({"x": _on(ROLE, ports=((6379, "TCP"),))})
        self.assertEqual({"closed"}, set(policies))
        closed = policies["closed"]
        self.assertEqual({}, closed["podSelector"])
        self.assertEqual(["Ingress", "Egress"], closed["policyTypes"])
        self.assertEqual([{"from": [{"podSelector": {}}]}], closed["ingress"])

    def test_consumers_reach_the_shared_service_on_its_port_only(self) -> None:
        policies = _policies(
            {
                "x": _on(ROLE, ports=((6379, "TCP"),)),
                "private": _on(ports=((5432, "TCP"),)),
            },
            consumers=("web-app-b", "web-app-a"),
        )
        self.assertEqual({"closed", "opens-x"}, set(policies))
        opened = policies["opens-x"]
        self.assertEqual([(["web-app-a", "web-app-b"], [6379])], _openings(opened))
        self.assertEqual(["x"], _names(opened["podSelector"]))

    def test_the_entry_point_reaches_the_proxied_port_only(self) -> None:
        web, metrics = (8080, "TCP"), (9090, "TCP")
        policies = _policies(
            {
                "web": _on(ENTRY, ports=(web, metrics), proxied=(web,)),
                "worker": _on(ENTRY, ports=(metrics,)),
            },
            role="web-app-x",
        )
        self.assertEqual({"closed", "opens-web"}, set(policies))
        self.assertEqual([([ENTRY], [8080])], _openings(policies["opens-web"]))

    def test_consumers_and_the_entry_point_keep_their_own_ports(self) -> None:
        web, api = (8080, "TCP"), (9000, "TCP")
        policies = _policies(
            {"web": _on(ROLE, ports=(web, api), proxied=(web,))},
            consumers=("web-app-a",),
        )
        self.assertEqual(
            [(["web-app-a"], [8080, 9000]), ([ENTRY], [8080])],
            _openings(policies["opens-web"]),
        )

    def test_everyone_reaches_a_public_port_and_nothing_else(self) -> None:
        web, metrics = (443, "TCP"), (9090, "TCP")
        policies = _policies(
            {"edge": _on(ports=(web, metrics), public=(web,))}, role=ENTRY
        )
        self.assertEqual(
            [{"ports": [{"port": 443, "protocol": "TCP"}]}],
            policies["opens-edge"]["ingress"],
        )

    def test_the_entry_point_alone_may_call_every_role(self) -> None:
        def callable_by_label(role: str) -> list[dict[str, str]]:
            closed = _policies({"x": _on()}, role=role)["closed"]
            return [
                target["namespaceSelector"]["matchLabels"]
                for rule in closed["egress"]
                for target in rule["to"]
                if "ports" not in rule and "namespaceSelector" in target
            ]

        self.assertEqual([{MANAGED_LABEL: MANAGER}], callable_by_label(ENTRY))
        self.assertEqual([], callable_by_label("web-app-x"))

    def test_only_the_services_on_a_foreign_network_reach_it(self) -> None:
        policies = _policies(
            {"app": _on("svc-db-y"), "worker": _on("svc-db-y"), "docs": _on()},
            role="web-app-x",
        )
        used = policies["uses-svc-db-y"]
        self.assertEqual(["Egress"], used["policyTypes"])
        self.assertEqual(["app", "worker"], _names(used["podSelector"]))
        ((target,),) = [rule["to"] for rule in used["egress"]]
        self.assertEqual(["svc-db-y"], _names(target["namespaceSelector"]))

    def test_a_used_network_without_a_port_is_refused(self) -> None:
        services = {"x": _on(ROLE), "private": _on(ports=((5432, "TCP"),))}
        with self.assertRaisesRegex(RenderError, "web-app-a use its network, and no"):
            _policies(services, consumers=("web-app-a",))

    def test_the_internet_leaves_out_the_servers_and_the_cluster(self) -> None:
        blocks = {
            target["ipBlock"]["cidr"]: target["ipBlock"]["except"]
            for rule in _policies({"x": _on()})["closed"]["egress"]
            for target in rule["to"]
            if "ipBlock" in target
        }
        self.assertEqual(
            {
                "0.0.0.0/0": ["10.42.0.0/16", "169.254.0.0/16", NODE],
                "::/0": ["2001:db8::1/128", "fe80::/10"],
            },
            blocks,
        )


if __name__ == "__main__":
    unittest.main()
