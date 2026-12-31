# covers: roles/svc-ai-agent-broker/** roles/svc-k3s-member/templates/runtime_class.yml.j2 group_vars/** plugins/** utils/** tests/integration/infrastructure/kubernetes/**
from __future__ import annotations

import copy
import ipaddress
import json
import unittest

from tests.utils.cel import refusals
from utils.kubernetes.cluster import ENFORCE_LABEL, RESTRICTED

from . import _agents

BROKER = "svc-ai-agent-broker"
AGENTS = "svc-ai-agent-broker-agents"
ABSENT = "absent"
AGENT = ("spec", "containers", 0)
REFUSED = (
    (("spec", "runtimeClassName"), ABSENT),
    (("spec", "runtimeClassName"), "other"),
    (("spec", "automountServiceAccountToken"), ABSENT),
    (("spec", "automountServiceAccountToken"), True),
    (("spec", "volumes", 1), {"name": "server", "hostPath": {"path": "/"}}),
    (("spec", "volumes", 1), {"name": "key", "secret": {"secretName": "key"}}),
    ((*AGENT, "envFrom"), [{"secretRef": {"name": "key"}}]),
    ((*AGENT, "env"), [{"name": "KEY", "valueFrom": {"secretKeyRef": {}}}]),
    ((*AGENT, "image"), "example.org/other:1"),
    (("spec", "initContainers", 0, "image"), "example.org/other:1"),
    ((*AGENT, "resources", "limits", "ephemeral-storage"), ABSENT),
    (("spec", "nodeName"), "n1"),
    (("spec", "nodeSelector"), {"kubernetes.io/hostname": "n1"}),
    (("spec", "affinity"), {"nodeAffinity": {}}),
    (("spec", "tolerations"), [{"operator": "Exists"}]),
    (("spec", "priority"), 1000),
    (("metadata", "finalizers"), ["example.org/kept"]),
    (("spec", "terminationGracePeriodSeconds"), 10**8),
)
ADDED_BY_THE_CLUSTER = {
    "priority": 0,
    "tolerations": [
        {"key": f"node.kubernetes.io/{state}", "effect": "NoExecute"}
        for state in ("not-ready", "unreachable")
    ],
}


def _changed(pod: dict, path: tuple, value: object) -> dict:
    """
    Args:
        pod: the pod of an agent.
        path: where it differs.
        value: what stands there, ABSENT for nothing.

    Returns:
        The changed copy.
    """
    pod = copy.deepcopy(pod)
    place = pod
    for part in path[:-1]:
        place = place[part]
    if value == ABSENT:
        del place[path[-1]]
    else:
        place[path[-1]] = value
    return pod


class WallCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.applied = _agents.applied()
        cls.objects = [item for given in cls.applied for item in given]

    def one(self, kind: str, namespace: str | None = None) -> dict:
        found = [
            item
            for item in self.objects
            if item["kind"] == kind and item["metadata"].get("namespace") == namespace
        ]
        self.assertEqual(1, len(found), f"{kind} in {namespace}")
        return found[0]

    def policy(self, operation: str) -> dict:
        """
        Args:
            operation: what someone does with a pod.

        Returns:
            The one policy that judges it.
        """
        (found,) = (
            item
            for item in self.objects
            if item["kind"] == "ValidatingAdmissionPolicy"
            and [operation]
            == item["spec"]["matchConstraints"]["resourceRules"][0]["operations"]
        )
        return found


class TestRightsOfTheBroker(WallCase):
    def test_the_right_goes_to_the_broker_in_the_namespace_of_the_agents_only(
        self,
    ) -> None:
        binding = self.one("RoleBinding", AGENTS)
        account = self.one("ServiceAccount", BROKER)["metadata"]["name"]
        self.assertEqual(
            [{"kind": "ServiceAccount", "name": account, "namespace": BROKER}],
            binding["subjects"],
        )
        self.assertEqual(
            self.one("Role", AGENTS)["metadata"]["name"], binding["roleRef"]["name"]
        )
        kinds = {item["kind"] for item in self.objects}
        self.assertFalse({"ClusterRole", "ClusterRoleBinding"} & kinds)


class TestAdmission(WallCase):
    def test_each_policy_refuses_in_the_namespace_of_the_agents(self) -> None:
        bindings = {
            item["spec"]["policyName"]: item["spec"]
            for item in self.objects
            if item["kind"] == "ValidatingAdmissionPolicyBinding"
        }
        for operation in ("CREATE", "DELETE"):
            with self.subTest(operation):
                policy = self.policy(operation)
                binding = bindings[policy["metadata"]["name"]]
                self.assertEqual(["Deny"], binding["validationActions"])
                self.assertEqual("Fail", policy["spec"]["failurePolicy"])
                self.assertEqual(
                    {"kubernetes.io/metadata.name": AGENTS},
                    binding["matchResources"]["namespaceSelector"]["matchLabels"],
                )

    def test_a_stop_gives_an_agent_no_more_time_than_the_broker_does(self) -> None:
        policy = self.policy("DELETE")
        pod = next(iter(_agents.agents().values()))
        grace = pod["spec"]["terminationGracePeriodSeconds"]
        for seconds, count in ((0, 0), (grace, 0), (grace + 1, 1), (10**8, 1)):
            with self.subTest(seconds=seconds):
                asked = {"options": {"gracePeriodSeconds": seconds}}
                self.assertEqual(count, len(refusals(policy, {"request": asked})))
        self.assertEqual([], refusals(policy, {"request": {"options": {}}}))

    def test_the_policy_lets_the_agents_of_the_broker_in(self) -> None:
        policy = self.policy("CREATE")
        for platform, pod in _agents.agents().items():
            with self.subTest(platform):
                self.assertEqual([], refusals(policy, {"object": pod}))
                pod["spec"].update(ADDED_BY_THE_CLUSTER)
                self.assertEqual([], refusals(policy, {"object": pod}))

    def test_the_runtime_of_the_own_cluster_adds_nothing_the_walls_refuse(self) -> None:
        runtime = _agents.runtime_class()
        added = runtime.get("scheduling", {})
        policy = self.policy("CREATE")
        for platform, pod in _agents.agents().items():
            with self.subTest(platform):
                self.assertEqual(
                    runtime["metadata"]["name"], pod["spec"]["runtimeClassName"]
                )
                pod["spec"].update(ADDED_BY_THE_CLUSTER)
                pod["spec"]["tolerations"] = [
                    *ADDED_BY_THE_CLUSTER["tolerations"],
                    *added.get("tolerations", []),
                ]
                if "nodeSelector" in added:
                    pod["spec"]["nodeSelector"] = added["nodeSelector"]
                self.assertEqual([], refusals(policy, {"object": pod}))
        self.assertNotIn("overhead", runtime, "the quota has no room for it")

    def test_each_rule_refuses_what_an_agent_must_not_ask_for(self) -> None:
        policy = self.policy("CREATE")
        pod = next(iter(_agents.agents().values()))
        refusing = set()
        for path, value in REFUSED:
            with self.subTest(path=path, value=value):
                refused = refusals(policy, {"object": _changed(pod, path, value)})
                self.assertEqual(1, len(refused), refused)
                refusing.update(refused)
        self.assertEqual(
            {rule["message"] for rule in policy["spec"]["validations"]}, refusing
        )

    def test_the_namespace_of_the_agents_takes_restricted_pods_only(self) -> None:
        (labels,) = (
            item["metadata"]["labels"]
            for item in self.objects
            if item["kind"] == "Namespace" and item["metadata"]["name"] == AGENTS
        )
        self.assertEqual(RESTRICTED, labels[ENFORCE_LABEL])

    def test_the_quota_has_room_for_every_agent_and_for_no_more(self) -> None:
        hard = self.one("ResourceQuota", AGENTS)["spec"]["hard"]
        count = int(hard["pods"])
        bounded = {
            name.removeprefix("limits."): float(value)
            for name, value in hard.items()
            if name.startswith("limits.")
        }
        largest = dict.fromkeys(bounded, 0.0)
        for pod in _agents.agents().values():
            for step in (*pod["spec"]["initContainers"], *pod["spec"]["containers"]):
                self.assertEqual(set(bounded), set(step["resources"]["limits"]))
            limits = pod["spec"]["containers"][0]["resources"]["limits"]
            asked = {**limits, "cpu": int(limits["cpu"].removesuffix("m")) / 1000}
            for name in bounded:
                largest[name] = max(largest[name], float(asked[name]))
        self.assertEqual(
            bounded, {name: value * count for name, value in largest.items()}
        )

    def test_pods_that_ended_fill_the_namespace_no_further_than_the_quota(self) -> None:
        hard = self.one("ResourceQuota", AGENTS)["spec"]["hard"]
        self.assertGreater(int(hard["count/pods"]), int(hard["pods"]))

    def test_a_wall_the_cluster_refuses_leaves_the_broker_without_its_right(
        self,
    ) -> None:
        rights = {"ServiceAccount", "Role", "RoleBinding"}
        *walls, account = ({item["kind"] for item in given} for given in self.applied)
        self.assertEqual(rights, account)
        self.assertTrue(walls)
        for kinds in walls:
            self.assertFalse(rights & kinds)


class TestWalls(WallCase):
    def reaches(self, policy: dict) -> list[tuple[dict, set[int]]]:
        """
        Args:
            policy: a NetworkPolicy.

        Returns:
            Every target it opens, with the ports; no port means all of them.
        """
        return [
            (target, {port["port"] for port in rule.get("ports", [])})
            for rule in policy["spec"]["egress"]
            for target in rule["to"]
        ]

    def test_only_the_broker_calls_an_agent(self) -> None:
        policy = self.one("NetworkPolicy", AGENTS)["spec"]
        self.assertEqual({}, policy["podSelector"])
        self.assertEqual(["Ingress", "Egress"], policy["policyTypes"])
        sources = [source for rule in policy["ingress"] for source in rule["from"]]
        self.assertEqual(
            [
                {
                    "namespaceSelector": {
                        "matchLabels": {"kubernetes.io/metadata.name": BROKER}
                    },
                    "podSelector": {
                        "matchLabels": {"app.kubernetes.io/name": "agent-broker"}
                    },
                }
            ],
            sources,
        )

    def test_an_agent_reaches_two_namespaces_on_one_port_each(self) -> None:
        opened = {
            target["namespaceSelector"]["matchLabels"][
                "kubernetes.io/metadata.name"
            ]: ports
            for target, ports in self.reaches(self.one("NetworkPolicy", AGENTS))
            if "ipBlock" not in target
        }
        self.assertEqual({"kube-system": {53}, BROKER: {_agents.PORT}}, opened)

    def test_the_open_internet_leaves_out_the_cluster_and_every_private_network(
        self,
    ) -> None:
        blocks = [
            target["ipBlock"]
            for target, _ports in self.reaches(self.one("NetworkPolicy", AGENTS))
            if "ipBlock" in target
        ]
        self.assertEqual(1, len(blocks), json.dumps(blocks))
        closed = [ipaddress.ip_network(entry) for entry in blocks[0]["except"]]
        private = ("10.42.7.7", "10.43.0.1", "172.20.0.5", "192.168.178.1")
        shared = ("169.254.169.254", "100.100.100.100")
        for address, refused in (
            *((address, True) for address in _agents.SERVERS.values()),
            *((address, True) for address in (*private, *shared)),
            ("198.51.100.7", False),
        ):
            with self.subTest(address):
                self.assertEqual(
                    refused,
                    any(ipaddress.ip_address(address) in entry for entry in closed),
                )

    def test_the_broker_reaches_the_api_and_no_other_port_of_a_server(self) -> None:
        opened = {
            (target["ipBlock"]["cidr"], *ports)
            for target, ports in self.reaches(self.one("NetworkPolicy", BROKER))
            if "ipBlock" in target
        }
        self.assertEqual(
            {(f"{ip}/32", _agents.API_PORT) for ip in _agents.SERVERS.values()},
            opened,
        )


if __name__ == "__main__":
    unittest.main()
