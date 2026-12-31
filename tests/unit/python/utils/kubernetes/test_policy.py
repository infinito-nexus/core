# covers: utils/kubernetes/** utils/networks/**
from __future__ import annotations

import unittest
from typing import Any

from utils.kubernetes.cluster import NAMESPACE_LABEL
from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import MANAGED_LABEL, MANAGER
from utils.kubernetes.policy import (
    CALLER,
    Attached,
    addresses,
    close_ports,
    network_policies,
)
from utils.networks.kubernetes import CONSUMERS
from utils.networks.metrics import Reader

ROLE = "svc-db-x"
ENTRY = "svc-entry"
NODE = "192.0.2.10/32"
CLOSED = ("192.0.2.10", "10.42.0.1", "10.42.0.0/16", "fe80::1", "2001:db8::1")
DNS_RULE = {
    "to": [{"namespaceSelector": {"matchLabels": {NAMESPACE_LABEL: "names"}}}],
    "ports": [{"port": 5353, "protocol": "UDP"}],
}


def _on(
    *networks: str,
    ports: tuple[tuple[int, str], ...] = (),
    proxied: tuple[tuple[int, str], ...] = (),
    public: tuple[tuple[int, str], ...] = (),
    ends: bool = False,
) -> Attached:
    return Attached(frozenset(networks), ports, proxied, public, ends)


def _policies(
    services: dict[str, Attached],
    consumers: tuple[str, ...] = (),
    role: str = ROLE,
    reader: Reader | None = None,
) -> dict[str, dict[str, Any]]:
    return {
        item["metadata"]["name"]: item["spec"]
        for item in network_policies(
            role, services, consumers, ENTRY, CLOSED, DNS_RULE, reader
        )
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

    def test_a_closed_role_asks_the_servers_of_this_cluster_for_names(self) -> None:
        self.assertIn(DNS_RULE, _policies({"x": _on()})["closed"]["egress"])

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

    def test_a_reader_reaches_the_port_it_reads_only(self) -> None:
        web, metrics = (8080, "TCP"), (9100, "TCP")
        services = {
            "web": _on(ports=(web, metrics)),
            "worker": _on(ports=(metrics,)),
        }
        policies = _policies(services, reader=Reader("web-app-r", "web", 9100))
        self.assertEqual({"closed", "opens-web"}, set(policies))
        opened = policies["opens-web"]
        self.assertEqual([(["web-app-r"], [9100])], _openings(opened))
        self.assertEqual(["web"], _names(opened["podSelector"]))

    def test_a_reader_opens_nothing_for_the_consumers(self) -> None:
        service = _on(ROLE, ports=((6379, "TCP"), (9121, "TCP")))
        policies = _policies(
            {"x": service, "private": _on(ports=((9121, "TCP"),))},
            consumers=("web-app-a",),
            reader=Reader("web-app-r", "private", 9121),
        )
        self.assertEqual(
            [(["web-app-r"], [9121])], _openings(policies["opens-private"])
        )
        self.assertEqual(
            [(["web-app-a"], [6379, 9121])], _openings(policies["opens-x"])
        )

    def test_a_reader_of_a_port_nobody_declares_fails(self) -> None:
        for service, port in (("web", 9), ("gone", 8080)):
            with (
                self.subTest(service=service),
                self.assertRaisesRegex(RenderError, "does not declare it"),
            ):
                _policies(
                    {"web": _on(ports=((8080, "TCP"),))},
                    reader=Reader("web-app-r", service, port),
                )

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

    def test_every_service_on_a_used_network_needs_a_port(self) -> None:
        database = _on(ROLE, ports=((5432, "TCP"),))
        services = {"x": _on(ROLE), "y": _on(ROLE), "db": database, "private": _on()}
        with self.assertRaisesRegex(RenderError, "web-app-a use .* no port: x, y$"):
            _policies(services, consumers=("web-app-a",))

    def test_a_used_network_needs_a_service(self) -> None:
        for services in ({"private": _on()}, {"task": _on(ROLE, ends=True)}):
            with (
                self.subTest(services),
                self.assertRaisesRegex(RenderError, "no service on it declares"),
            ):
                _policies(services, consumers=("web-app-a",))

    def test_a_task_that_ends_needs_no_port(self) -> None:
        services = {
            "x": _on(ROLE, ports=((6379, "TCP"),)),
            "task": _on(ROLE, ends=True),
        }
        policies = _policies(services, consumers=("web-app-a",))
        self.assertEqual({"closed", "opens-x"}, set(policies))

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


class TestAddresses(unittest.TestCase):
    def test_an_address_and_the_range_around_it_become_one_peer(self) -> None:
        self.assertEqual(
            [
                {"ipBlock": {"cidr": "10.42.0.0/16"}},
                {"ipBlock": {"cidr": NODE}},
                {"ipBlock": {"cidr": "2001:db8::1/128"}},
            ],
            addresses(CLOSED),
        )

    def test_an_address_that_comes_with_a_pod_changes_no_rule(self) -> None:
        self.assertEqual(
            addresses(["192.0.2.10", "fe80::1"]),
            addresses(["192.0.2.10", "fe80::2", "fe80::3"]),
        )


class TestClosePorts(unittest.TestCase):
    OPEN, OWN = (80, "TCP"), (81, "TCP")

    def openings(
        self, consumers: list[str], callers: dict[str, str]
    ) -> list[tuple[list[str], list[int]]]:
        exposed = {"expose": ["80", 81, "53/tcp", "53/udp"]}
        model = {
            "services": {"app": {CALLER: callers, **exposed}},
            "networks": {ROLE: {CONSUMERS: consumers}},
        }
        close_ports(ROLE, model)
        self.assertEqual({"app": exposed}, model["services"])
        policies = _policies(
            {"app": _on(ROLE, ports=(self.OPEN, self.OWN))},
            consumers=model["networks"][ROLE][CONSUMERS],
        )
        return _openings(policies["opens-app"])

    def test_a_port_with_a_caller_is_closed_to_the_other_consumers(self) -> None:
        self.assertCountEqual(
            [(["web-app-a", "web-app-b"], [80]), (["web-app-c"], [80, 81])],
            self.openings(["web-app-a", "web-app-b", "web-app-c"], {"81": "web-app-c"}),
        )

    def test_a_port_whose_caller_is_not_deployed_stays_closed(self) -> None:
        self.assertEqual(
            [(["web-app-a"], [80])],
            self.openings(["web-app-a"], {"81": "web-app-c"}),
        )

    def test_a_consumer_that_reaches_no_port_gets_no_opening(self) -> None:
        self.assertEqual(
            [(["web-app-c"], [80, 81])],
            self.openings(
                ["web-app-a", "web-app-c"], {"80": "web-app-c", "81": "web-app-c"}
            ),
        )

    def test_a_service_is_marked_by_the_name_it_has_in_the_cluster(self) -> None:
        marked = {"expose": [80, 81], CALLER: {81: "web-app-c"}}
        network = {CONSUMERS: ["web-app-a"]}
        close_ports(ROLE, {"services": {"app_x": marked}, "networks": {ROLE: network}})
        policies = _policies(
            {"app-x": _on(ROLE, ports=(self.OPEN, self.OWN))},
            consumers=network[CONSUMERS],
        )
        self.assertEqual([(["web-app-a"], [80])], _openings(policies["opens-app-x"]))

    def test_a_port_that_expose_does_not_name_fails_for_every_consumer(self) -> None:
        for port in ("82", "81-83", "53"):
            for consumers in ([], ["web-app-a"], ["web-app-c"]):
                with (
                    self.subTest(port=port, consumers=consumers),
                    self.assertRaisesRegex(RenderError, f"'app': x-caller: '{port}' "),
                ):
                    self.openings(consumers, {port: "web-app-c"})

    def test_a_role_without_a_caller_or_a_network_keeps_its_model(self) -> None:
        for networks in ({}, {ROLE: {CONSUMERS: ["web-app-a"]}}):
            with self.subTest(networks):
                model = {"services": {"x": {}}, "networks": networks}
                close_ports(ROLE, model)
                policies = _policies(
                    {"x": _on(ROLE, ports=(self.OPEN,))},
                    consumers=networks.get(ROLE, {}).get(CONSUMERS, ()),
                )
                self.assertEqual(bool(networks), "opens-x" in policies)


if __name__ == "__main__":
    unittest.main()
