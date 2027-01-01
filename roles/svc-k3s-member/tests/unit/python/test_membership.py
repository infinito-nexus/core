from __future__ import annotations

import base64
import importlib.util
import tomllib
import unittest
import unittest.mock as mock
from typing import Any

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.kubernetes.probe import pods as probe_pods
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-k3s-member"
_SPEC = importlib.util.spec_from_file_location(
    "svc_k3s_member_sandbox", ROLE / "filter_plugins/k3s_sandbox.py"
)
_FILTERS = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_FILTERS)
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


class TestNameService(unittest.TestCase):
    def test_a_copy_needs_a_server_of_its_own(self) -> None:
        lost = ["True", "Unknown", "False"]
        for wanted, answers, copies in (
            (2, ["True"], 1),
            (2, ["True"] * 3, 2),
            (2, lost, 1),
            (2, [], 1),
            (0, ["True"] * 3, 1),
        ):
            with self.subTest(wanted=wanted, answers=answers):
                found = templar(
                    "s1",
                    K3S={"name_service_copies": wanted},
                    k3s_answering={"stdout_lines": answers},
                ).template(trusted("{{ K3S_NAME_SERVICE_COPIES }}"))
                self.assertEqual(copies, found)


class TestSandbox(unittest.TestCase):
    def setUp(self) -> None:
        self.member = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["member"]
        self.given = {"K3S": self.member, "SANDBOX_RUNTIME": "sandbox"}

    def task(self, file: str, part: str) -> dict[str, Any]:
        """
        Args:
            file: a task file of the role.
            part: a part of the name of the task.
        """
        tasks = load_yaml_any(str(ROLE / "tasks" / file))
        tasks += [inner for task in tasks for inner in task.get("block", [])]
        return next(task for task in tasks if part in task.get("name", ""))

    def test_only_a_cluster_with_an_app_that_needs_it_gets_the_sandbox(self) -> None:
        for file, part in (
            ("00_core.yml", "off the kernel of its server"),
            ("02_gate.yml", "Prove the sandbox"),
        ):
            condition = trusted(self.task(file, part)["when"])
            for names, wanted in (([], False), (["web-app-agent"], True)):
                with self.subTest(file=file, names=names):
                    known = templar("s1", K3S_SANDBOXED_ROLES=names)
                    self.assertIs(wanted, known.evaluate_conditional(condition))

    def test_an_app_that_only_one_server_names_counts_for_all_of_them(self) -> None:
        given = {
            node: {"group_names": ["svc-k3s-member", *more]}
            for node, more in {
                "s1": [],
                "s2": [],
                "s3": [],
                "a1": ["web-app-x"],
            }.items()
        }
        named = templar("s1", hostvars=given).template(trusted("{{ K3S_ROLES }}"))
        self.assertEqual({"svc-k3s-member", "web-app-x"}, set(named))

    def test_an_app_that_is_off_in_the_cluster_brings_no_sandbox(self) -> None:
        needed = _FILTERS.FilterModule().filters()["k3s_sandboxed_roles"]
        applications = {name: {"services": {"kata": {}}} for name in ("on", "off")}
        with mock.patch.object(_FILTERS, "kubernetes_roles", return_value=["on"]):
            self.assertEqual(["on"], needed(["on", "off"], applications))

    def test_the_class_leads_to_a_program_every_server_gets(self) -> None:
        config = tomllib.loads(rendered("containerd.toml.j2", "s1", **self.given))
        (known,) = config["plugins"].values()
        offered = DataLoader().load(
            rendered("runtime_class.yml.j2", "s1", **self.given)
        )
        self.assertEqual("sandbox", offered["metadata"]["name"])
        runtime = known["containerd"]["runtimes"][offered["handler"]]
        *_, name, version = runtime["runtime_type"].split(".")
        programs = self.member["sandbox"]["programs"]
        self.assertIn(f"containerd-shim-{name}-{version}", programs)
        self.assertIn(name, programs)
        role = templar("s1", **self.given)
        self.assertEqual(
            role.template(trusted("{{ K3S_SANDBOX_CONFIG }}")),
            runtime["options"]["ConfigPath"],
        )

    def test_the_sandbox_reads_every_option_of_the_role(self) -> None:
        read = tomllib.loads(rendered("sandbox.toml.j2", "s1", **self.given))
        self.assertEqual(self.member["sandbox"]["options"], read["runsc_config"])

    def test_a_changed_runtime_restarts_the_server(self) -> None:
        task = self.task("01_start.yml", "Compare what k3s last started with")
        content = trusted(task["ansible.builtin.copy"]["content"])
        kept = {
            name: {"checksum": name}
            for name in ("k3s_config", "k3s_registries", "k3s_service")
        }
        without, before, after = (
            templar("s1", **kept, k3s_sandbox={"stat": found}).template(content)
            for found in (
                {"exists": False},
                {"exists": True, "checksum": "before"},
                {"exists": True, "checksum": "after"},
            )
        )
        self.assertEqual(3, len({without, before, after}))
        self.assertEqual([*kept], without.split()[-len(kept) :])

    def test_a_server_that_cannot_start_a_sandbox_stops_the_run(self) -> None:
        task = self.task("utils/sandbox/gate.yml", "beside its sandbox")
        for lines, named in (
            (["s1 runc sandbox ", "s2 sandbox runc "], []),
            (["s1 runc sandbox ", "s2 runc "], ["s2"]),
            (["s1 sandbox-old ", "s2 "], ["s1", "s2"]),
        ):
            with self.subTest(lines=lines):
                known = templar(
                    "s1",
                    **self.given,
                    **trusted(task["vars"]),
                    k3s_runtimes={"stdout_lines": lines},
                )
                asserted = task["ansible.builtin.assert"]
                verdict = known.evaluate_conditional(trusted(asserted["that"]))
                self.assertIs(not named, verdict)
                said = known.template(trusted(asserted["fail_msg"]))
                self.assertTrue(said.strip().endswith(f": {', '.join(named)}".strip()))

    def test_a_pod_that_finds_the_kernel_of_its_server_stops_the_run(self) -> None:
        task = self.task("utils/sandbox/kernel.yml", "on the kernel of its server")
        asserted = task["ansible.builtin.assert"]
        for ended, kernel, held in (
            (0, "4.4.0", True),
            (0, "6.8.0-server", False),
            (0, "", False),
            (1, "4.4.0", False),
        ):
            with self.subTest(ended=ended, kernel=kernel):
                known = templar(
                    "s1",
                    **self.given,
                    k3s_proven="s2",
                    k3s_proof_wait={"rc": ended, "stderr": "timed out"},
                    k3s_proof_kernel={"stdout": kernel},
                    k3s_proof_events={"stdout": ""},
                    k3s_server_kernel={"stdout": "6.8.0-server"},
                )
                verdict = all(
                    known.evaluate_conditional(condition)
                    for condition in trusted(asserted["that"])
                )
                self.assertIs(held, verdict)
                self.assertIn("s2", known.template(trusted(asserted["fail_msg"])))

    def test_the_pod_of_the_proof_starts_in_the_sandbox_of_the_named_server(
        self,
    ) -> None:
        resources = self.member["sandbox"]["proof"]["resources"]
        pod = _FILTERS.k3s_proof_pod("shell:1", "proof", "s2", "sandbox", resources)
        self.assertEqual("sandbox", pod["spec"]["runtimeClassName"])
        self.assertEqual("s2", pod["spec"]["nodeName"])
        self.assertIs(pod["spec"]["automountServiceAccountToken"], False)
        (container,) = pod["spec"]["containers"]
        self.assertEqual(
            probe_pods.container("shell:1")["securityContext"],
            container["securityContext"],
        )

    def test_the_pod_of_the_proof_goes_away_whatever_happened(self) -> None:
        proof = self.task("utils/sandbox/kernel.yml", "take it away again")
        (cleanup,) = proof["always"]
        known = templar("s1", **self.given, k3s_proven="s2")
        called = known.template(trusted(cleanup["ansible.builtin.command"]["argv"]))
        pod = known.template(trusted("{{ K3S_PROOF }}"))
        self.assertLess(called.index("delete"), called.index(pod))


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
