# covers: roles/test-e2e-cli/files/shared/mcp/** roles/test-e2e-cli/templates/mcp/test.env.j2 plugins/filter/mcp/declared_rules.py roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml plugins/lookup/container_address.py utils/kubernetes/policy.py utils/networks/proxy.py group_vars/all/08_networks.yml utils/roles/pod.py roles/sys-svc-container/tests/integration/python/files/** roles/test-e2e-cli/tests/integration/python/test_mcp_env_render.py
from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

from utils.cache.applications import get_application_defaults
from utils.cache.yaml import load_yaml_any
from utils.kubernetes.policy import Attached, entry_rule, network_policies
from utils.modes import KUBERNETES
from utils.networks.proxy import REVERSE_PROXY_APPLICATION_ID

from . import PROJECT_ROOT
from .test_mcp_env_render import _entries, _render

_pods = importlib.import_module(
    "roles.sys-svc-container.tests.integration.python.files._pods"
)

SHARED = PROJECT_ROOT / "roles/test-e2e-cli/files/shared/mcp"
PROVIDER = "web-app-jellyfin"
OTHER = "svc-ai-tika"
TOLD = Path(__file__).with_name("fixtures") / "_told.py"
NETWORKS = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/08_networks.yml"))
CLUSTER = ["10.42.0.0/16", "10.43.0.0/16", "192.0.2.7"]
RANGES = {
    "the pods": {"cidr": "10.42.0.0/16"},
    "one pod": {"cidr": "10.42.3.4/32"},
    "a range around the pods": {"cidr": "10.0.0.0/8"},
    "a server": {"cidr": "192.0.2.0/24"},
    "the addresses of the link": {"cidr": "169.254.169.254/32"},
    "everything but half of the pods": {
        "cidr": "0.0.0.0/0",
        "except": ["10.42.0.0/17", "10.43.0.0/16", "192.0.2.7/32"],
    },
}
OPENINGS = {
    "every namespace": {"to": [{"namespaceSelector": {}}]},
    "every address": {},
    "any namespace but one": {
        "to": [
            {
                "namespaceSelector": {
                    "matchExpressions": [
                        {
                            "key": "kubernetes.io/metadata.name",
                            "operator": "NotIn",
                            "values": [OTHER],
                        }
                    ]
                }
            }
        ]
    },
    "one other role": {
        "to": [
            {
                "namespaceSelector": {
                    "matchLabels": {"kubernetes.io/metadata.name": OTHER}
                }
            }
        ]
    },
}


NAMES = NETWORKS["NETWORK_KUBERNETES_DNS_RULE"]
PROXY = entry_rule(REVERSE_PROXY_APPLICATION_ID)
NAMESPACES = {
    "kube-system": NAMES,
    REVERSE_PROXY_APPLICATION_ID: PROXY,
}


def _widened(rule: dict) -> dict[str, dict]:
    """
    Args:
        rule: a declared egress rule.

    Returns:
        The rules that open the same namespace beyond it, each by its name.
    """
    (peer,) = rule["to"]
    whole = {"to": [{"namespaceSelector": peer["namespaceSelector"]}]}
    other = {"to": [{**whole["to"][0], "podSelector": {"matchLabels": {"x": "y"}}}]}
    return {
        "on every port": whole,
        "on every port of the declared pods": {"to": rule["to"]},
        "on one more port": {
            **rule,
            "ports": [*rule["ports"], {"port": 6443, "protocol": "TCP"}],
        },
        "on a range from its ports on": {
            **rule,
            "ports": [{**port, "endPort": 6443} for port in rule["ports"]],
        },
        "for other pods": {**rule, **other},
    }


OPENINGS |= {
    f"{namespace} {name}": opened
    for namespace, rule in NAMESPACES.items()
    for name, opened in _widened(rule).items()
}


class TestMcpInPods(_pods.Pods, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.name_with(NAMES)
        declared = get_application_defaults(roles_dir=PROJECT_ROOT / "roles")
        self.service = declared[PROVIDER]["mcp"]["endpoint"]["service_key"]

    def name_with(self, rule: dict) -> None:
        """
        Args:
            rule: the egress rule that opens the name service of the cluster.
        """
        self.names = rule
        rendered = _render(
            PROVIDER,
            [PROVIDER],
            KUBERNETES,
            NETWORK_KUBERNETES_CLOSED_CIDRS=CLUSTER,
            NETWORK_KUBERNETES_DNS_RULE=rule,
        )
        self.given = {
            key: value.strip("'") for key, value in _entries(rendered).items()
        }

    def ask(self, script: Path) -> subprocess.CompletedProcess[str]:
        """
        Args:
            script: the check to run with the rendered environment.
        """
        return subprocess.run(
            ["bash", str(script)],
            capture_output=True,
            check=False,
            text=True,
            timeout=60,
            env={
                **self.given,
                "MCP_CORRELATION_ID": "probe",
                "SENT": self.given["MCP_AUTH_HEADER"],
                "PATH": f"{self.folder}{os.pathsep}{os.environ['PATH']}",
                "KUBECTL_LOG": str(self.log),
                "KUBECTL_ANSWER": str(self.answer),
                "KUBECTL_PODS": str(self.pods),
                "KUBECTL_JOBS": str(self.jobs),
            },
        )

    def policies(self, *networks: str, **opened: dict) -> list[dict]:
        """
        Args:
            networks: the roles whose network the sidecar joins.
            opened: an egress rule somebody added for every pod, as ``egress``.
        """
        services = {
            self.service: Attached(frozenset(networks), ports=((8080, "TCP"),)),
            "neighbour": Attached(frozenset({OTHER}), ports=((80, "TCP"),)),
        }
        written = network_policies(
            PROVIDER,
            services,
            [OTHER],
            REVERSE_PROXY_APPLICATION_ID,
            CLUSTER,
            self.names,
        )
        added = [
            {
                "spec": {
                    "podSelector": {},
                    "policyTypes": ["Egress"],
                    "egress": [rule],
                }
            }
            for rule in opened.values()
        ]
        return written + added

    def judged(self, policies: list[dict]) -> subprocess.CompletedProcess[str]:
        """
        Args:
            policies: the NetworkPolicies the cluster answers with.
        """
        self.answer.write_text(json.dumps({"items": policies}))
        return self.ask(SHARED / "isolation.sh")

    def isolation(
        self, *networks: str, **opened: dict
    ) -> subprocess.CompletedProcess[str]:
        """
        Args:
            networks: see :meth:`policies`.
            opened: see :meth:`policies`.
        """
        return self.judged(self.policies(*networks, **opened))

    def test_the_contract_is_checked_from_inside_the_pod(self) -> None:
        staged = self.folder / "contract.sh"
        shutil.copy(SHARED / "contract.sh", staged)
        shutil.copy(TOLD, staged.with_suffix(".py"))
        done = self.ask(staged)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(f"{self.given['MCP_URL']} True\n", done.stdout)
        self.assertIn(
            f"--namespace {PROVIDER} deployment/{self.service} ", self.asked()[0]
        )
        self.assertNotIn(self.given["MCP_AUTH_HEADER"], "".join(self.called()))

    def test_a_sidecar_on_the_network_of_its_role_passes(self) -> None:
        done = self.isolation(PROVIDER)
        self.assertEqual(0, done.returncode, done.stderr)

    def test_a_sidecar_on_the_network_of_another_role_is_rejected(self) -> None:
        done = self.isolation(PROVIDER, OTHER)
        self.assertEqual(1, done.returncode)
        self.assertIn(f"beyond its declared networks ({OTHER})", done.stderr)

    def test_an_opening_for_every_pod_is_rejected(self) -> None:
        for name, rule in OPENINGS.items():
            with self.subTest(name):
                done = self.isolation(PROVIDER, egress=rule)
                self.assertEqual(1, done.returncode)
                self.assertIn("beyond its declared networks", done.stderr)

    def test_every_pod_of_the_name_service_is_more_than_it_declares(self) -> None:
        (peer,) = NAMES["to"]
        whole = {"to": [{"namespaceSelector": peer["namespaceSelector"]}]}
        done = self.isolation(PROVIDER, egress={**NAMES, **whole})
        self.assertEqual(1, done.returncode)
        self.assertIn("networks (kube-system:undeclared)", done.stderr)

    def test_a_declared_rule_that_is_missing_is_told(self) -> None:
        for namespace, rule in NAMESPACES.items():
            with self.subTest(namespace):
                policies = self.policies(PROVIDER)
                policies[0]["spec"]["egress"].remove(rule)
                done = self.judged(policies)
                self.assertEqual(1, done.returncode)
                self.assertIn(f"declared attachment ({namespace})", done.stderr)

    def test_a_range_that_enters_the_cluster_is_rejected(self) -> None:
        for name, block in RANGES.items():
            with self.subTest(name):
                done = self.isolation(PROVIDER, egress={"to": [{"ipBlock": block}]})
                self.assertEqual(1, done.returncode)
                self.assertIn(f"networks ({block['cidr']})", done.stderr)

    def test_a_service_that_no_policy_closes_is_rejected(self) -> None:
        policies = self.policies(PROVIDER)
        for policy in policies:
            policy["spec"]["policyTypes"] = ["Ingress"]
        for name, left in (("none", []), ("for callers only", policies)):
            with self.subTest(name):
                done = self.judged(left)
                self.assertEqual(1, done.returncode)
                self.assertIn("networks (*)", done.stderr)

    def test_a_name_service_on_a_server_opens_only_its_ports(self) -> None:
        ports = NAMES["ports"]
        others = {
            "every port": {},
            "one more port": {"ports": [*ports, {"port": 6443, "protocol": "TCP"}]},
            "a range from its port on": {
                "ports": [{**port, "endPort": 6443} for port in ports]
            },
        }
        for address in ("169.254.20.10/32", "192.0.2.7/32"):
            answering = {"to": [{"ipBlock": {"cidr": address}}]}
            self.name_with({**answering, "ports": ports})
            with self.subTest(address):
                done = self.isolation(PROVIDER)
                self.assertEqual(0, done.returncode, done.stderr)
            for name, opened in others.items():
                with self.subTest(address, opened=name):
                    done = self.isolation(PROVIDER, egress={**answering, **opened})
                    self.assertEqual(1, done.returncode)
                    self.assertIn(f"networks ({address})", done.stderr)

    def test_a_range_outside_the_cluster_passes(self) -> None:
        block = {"cidr": "10.40.0.0/14", "except": ["10.42.0.0/15"]}
        for name, opened in (("left out", block), ("v6", {"cidr": "2001:db8::/32"})):
            with self.subTest(name):
                done = self.isolation(PROVIDER, egress={"to": [{"ipBlock": opened}]})
                self.assertEqual(0, done.returncode, done.stderr)

    def test_a_cluster_of_unknown_ranges_is_not_judged(self) -> None:
        self.given["MCP_CLUSTER_RANGES"] = ""
        done = self.isolation(PROVIDER)
        self.assertNotEqual(0, done.returncode)
        self.assertIn("MCP_CLUSTER_RANGES", done.stderr)


if __name__ == "__main__":
    unittest.main()
