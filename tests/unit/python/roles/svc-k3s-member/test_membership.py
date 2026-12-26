from __future__ import annotations

import base64
import unittest
from typing import Any

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-k3s-member"
SERVERS = ["s1", "s2", "s3"]
ISSUED = ("server", "agent-issued", "agent-chosen")
NODE_LOSS_SECONDS = 45


def trusted(value: Any) -> Any:
    """
    Args:
        value: a parsed YAML value.

    Returns:
        The value with every string marked as a template.
    """
    if isinstance(value, dict):
        return {key: trusted(entry) for key, entry in value.items()}
    if isinstance(value, list):
        return [trusted(entry) for entry in value]
    return trust_as_template(value) if isinstance(value, str) else value


def templar(host: str, holders: tuple[str, ...] = (), **extra: Any) -> Templar:
    """
    Args:
        host: the host the role runs on.
        holders: hosts that already hold a part of the cluster.
        extra: variables laid over the role's own.
    """
    nodes = [*SERVERS, "a1"]
    variables = {
        **trusted(load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))),
        "K3S": {},
        "inventory_hostname": host,
        "ansible_play_hosts": nodes,
        "ansible_facts": {
            "architecture": "x86_64",
            "default_ipv4": {"address": "203.0.113.1", "interface": "eth0"},
            "locally_reachable_ips": {"ipv4": ["127.0.0.0/8"], "ipv6": ["::1"]},
            "lo": {"device": "lo"},
            "eth0": {"device": "eth0", "ipv4": {"address": "203.0.113.1"}},
            "br_lan": {
                "device": "br-lan",
                "ipv4": {"address": "192.0.2.1"},
                "ipv4_secondaries": [{"address": "192.0.2.99"}],
            },
        },
        "groups": {"svc-k3s-server": SERVERS, "svc-k3s-member": nodes},
        "hostvars": {
            node: {
                "k3s_node_ip": f"192.0.2.{index}",
                "k3s_state": {"stat": {"exists": node in holders}},
            }
            for index, node in enumerate(nodes, start=1)
        },
        "k3s_node_ip": "192.0.2.1",
        "k3s_public_ip": "192.0.2.1",
        "k3s_issued": {
            "results": [
                {"content": base64.b64encode(f"{token}\n".encode()).decode()}
                for token in ISSUED
            ]
        },
        "k3s_founds": False,
        "DOCKER_IN_CONTAINER": False,
        "KUBERNETES_POD_PIDS_LIMIT": 4096,
        "KUBERNETES_NODE_LOSS_SECONDS": NODE_LOSS_SECONDS,
        "NETWORK_KUBERNETES_DNS_RESOLVER": "198.51.100.138",
        "NETWORK_KUBERNETES_DOMAIN": "cluster.example",
        "NETWORK_KUBERNETES_POD_CIDR": "198.51.100.0/25",
        "NETWORK_KUBERNETES_SERVICE_CIDR": "198.51.100.128/25",
        "NETWORK_PUBLIC_DNS_RESOLVERS": ["192.0.2.53"],
        "networks": {"internet": {"dns": ""}},
        "FIREWALL_TABLE": "k3s",
        **extra,
    }
    return Templar(loader=DataLoader(), variables=variables)


def set_facts(host: str, holders: tuple[str, ...] = ()) -> dict[str, Any]:
    """Return what the role decides about *host*.

    Args:
        host: the host the role runs on.
        holders: hosts that already hold a part of the cluster.
    """
    task = next(
        task
        for task in load_yaml_any(str(ROLE / "tasks/00_core.yml"))
        if "k3s_founds" in task.get("ansible.builtin.set_fact", {})
    )
    return templar(host, holders).template(trusted(task["ansible.builtin.set_fact"]))


def rendered(name: str, host: str, **extra: Any) -> str:
    """
    Args:
        name: a template of the role.
        host: the host the role runs on.
        extra: variables laid over the role's own.
    """
    source = trust_as_template(read_text(str(ROLE / "templates" / name)))
    return templar(host, **extra).template(source)


class TestFounding(unittest.TestCase):
    def test_only_the_first_server_founds_a_cluster_nobody_holds(self) -> None:
        founders = [host for host in (*SERVERS, "a1") if set_facts(host)["k3s_founds"]]
        self.assertEqual(["s1"], founders)

    def test_a_replaced_first_server_joins_through_one_that_still_holds_it(
        self,
    ) -> None:
        facts = set_facts("s1", holders=("s2", "s3"))
        self.assertFalse(facts["k3s_founds"])
        self.assertEqual("s2", facts["k3s_entry_server"])

    def test_a_node_that_only_runs_apps_never_counts_as_a_holder(self) -> None:
        self.assertTrue(set_facts("s1", holders=("a1",))["k3s_founds"])


class TestSecrets(unittest.TestCase):
    def test_only_a_server_gets_the_secret_that_admits_servers(self) -> None:
        self.assertEqual("server", templar("s2").template(trusted("{{ K3S_TOKEN }}")))
        self.assertEqual(
            "agent-issued", templar("a1").template(trusted("{{ K3S_TOKEN }}"))
        )


class TestConfiguration(unittest.TestCase):
    def config(self, host: str, **extra: Any) -> dict[str, Any]:
        return DataLoader().load(rendered("config.yaml.j2", host, **extra))

    def test_a_node_that_only_runs_apps_takes_no_server_option(self) -> None:
        refused = {"agent-token-file", "cluster-cidr", "disable", "secrets-encryption"}
        self.assertLessEqual(refused, set(self.config("s1")))
        self.assertTrue(refused.isdisjoint(self.config("a1")))

    def test_the_names_of_the_cluster_end_in_the_domain_the_apps_use(self) -> None:
        self.assertEqual("cluster.example", self.config("s1")["cluster-domain"])

    def test_the_name_service_leaves_a_lost_server_as_soon_as_an_app(self) -> None:
        arguments = self.config("s1")["kube-apiserver-arg"]
        self.assertEqual(
            {
                f"default-{state}-toleration-seconds={NODE_LOSS_SECONDS}"
                for state in ("not-ready", "unreachable")
            },
            set(arguments),
        )
        self.assertNotIn("kube-apiserver-arg", self.config("a1"))

    def test_a_full_disk_has_to_free_less_than_its_threshold_again(self) -> None:
        options = dict(
            option.split("=", 1) for option in self.config("a1")["kubelet-arg"]
        )
        limits = dict(
            limit.split("<")
            for limit in options["eviction-hard"].split(",")
            if "fs." in limit
        )
        margins = dict(
            margin.split("=")
            for margin in options["eviction-minimum-reclaim"].split(",")
        )
        self.assertEqual(set(limits), set(margins))
        for disk, limit in limits.items():
            with self.subTest(disk=disk):
                self.assertRegex(margins[disk], r"^[1-9]\d*%$")
                self.assertLess(int(margins[disk][:-1]), int(limit[:-1]))

    def test_only_a_node_inside_a_container_leaves_the_host_limits_alone(self) -> None:
        for inside in (True, False):
            with self.subTest(inside=inside):
                config = self.config("a1", DOCKER_IN_CONTAINER=inside)
                self.assertIs(not inside, config["protect-kernel-defaults"])
                self.assertIs(inside, "kube-proxy-arg" in config)

    def test_only_visitors_are_sent_to_the_public_address(self) -> None:
        inner, public = "192.0.2.1", "203.0.113.1"
        for host, between_nodes in (
            ("s1", {"node-ip": inner, "advertise-address": inner}),
            ("a1", {"node-ip": inner}),
        ):
            with self.subTest(host=host):
                config = self.config(host, k3s_public_ip=public)
                self.assertEqual(
                    {**between_nodes, "node-external-ip": public},
                    {
                        key: config[key]
                        for key in config
                        if config[key] in (inner, public)
                    },
                )

    def test_the_tunnel_takes_the_interface_that_leads_to_the_other_servers(
        self,
    ) -> None:
        for host in ("s1", "a1"):
            with self.subTest(host=host):
                self.assertEqual("br-lan", self.config(host)["flannel-iface"])

    def test_an_address_that_is_not_the_first_of_its_interface_finds_none(self) -> None:
        for address in ("192.0.2.99", "198.51.100.200"):
            with self.subTest(address=address):
                found = templar("s1", k3s_node_ip=address).template(
                    trusted("{{ K3S_INTERFACE }}")
                )
                self.assertFalse(found)

    def test_an_own_name_server_replaces_the_public_ones(self) -> None:
        for dns, expected in (("", ["192.0.2.53"]), ("192.0.2.9", ["192.0.2.9"])):
            with self.subTest(dns=dns):
                self.assertEqual(
                    expected,
                    templar("s1", networks={"internet": {"dns": dns}}).template(
                        trusted("{{ K3S_RESOLVERS }}")
                    ),
                )


class TestFirewall(unittest.TestCase):
    def test_every_member_is_let_in_before_the_ports_are_closed(self) -> None:
        lines = [
            line.strip() for line in rendered("nftables.conf.j2", "s1").splitlines()
        ]
        self.assertIn(
            "elements = { 192.0.2.1, 192.0.2.2, 192.0.2.3, 192.0.2.4 }", lines
        )
        self.assertLess(
            lines.index("ip saddr @peers_ipv4 ip daddr @peers_ipv4 accept"),
            min(
                index
                for index, line in enumerate(lines)
                if line.endswith("drop") and not line.startswith("iifname")
            ),
        )


if __name__ == "__main__":
    unittest.main()
