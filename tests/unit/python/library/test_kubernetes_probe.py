# covers: library/kubernetes_probe.py utils/kubernetes/cluster.py utils/kubernetes/probe/objects.py utils/kubernetes/probe/pods.py utils/kubernetes/ranges.py
from __future__ import annotations

import json
import unittest
import unittest.mock as mock
from typing import Any

from tests.utils.kubernetes_modules import load_module
from utils.kubernetes.cluster import ENFORCE_LABEL

_MOD = load_module("kubernetes_probe")

CHECK = "infinito-check"
RESOLVER, DOMAIN = "10.43.0.10", "cluster.local"
NAMING = {
    "resolver": RESOLVER,
    "domain": DOMAIN,
    "dns_rule": {
        "to": [{"podSelector": {"matchLabels": {"k8s-app": "kube-dns"}}}],
        "ports": [{"port": 53, "protocol": "UDP"}],
    },
}
CLOSED = ("10.42.0.0/16", "10.43.0.0/16", "192.0.2.0/24")
PUSHED = "registry.example/infinito/check@sha256:" + "a" * 64
REFUSED = 'pods "check-level" is forbidden: violates PodSecurity "restricted:latest"'


class Customer:
    """A customer's cluster that answers the kubectl calls of the tests.

    Args:
        level: the level of Pod Security the cluster enforces; ``closed`` takes
            no pod at all.
        denies: whether network policies deny.
        ends: whether the pod that tries the policies comes to an end.
        entry: whether a Service gets an address from outside.
        starts: whether the pod of the test server starts.
        evicted: whether an evicted pod of the test server is left behind.
        pulls: whether a pod can pull the pushed image.
        resolver: the address its pods ask for names.
        domain: the domain its names end in.
        dns: what labels the pods that answer for names.
    """

    def __init__(self, **changes: Any) -> None:
        self.level = "restricted"
        self.resolver, self.domain, self.dns = RESOLVER, DOMAIN, "kube-dns"
        self.denies = self.ends = self.entry = self.pulls = self.starts = True
        self.evicted = False
        self.__dict__.update(changes)
        self.held: dict[tuple[str, str], dict[str, Any]] = {}
        self.created: set[tuple[str, str]] = set()
        self.foreign: set[str] = set()
        self.namespaces: set[str] = set()

    def __call__(self, arguments: list[str], data: str | None = None) -> str:
        found = getattr(self, arguments[0])(arguments[1:], data)
        return found if isinstance(found, str) else json.dumps(found)

    def create(self, arguments: list[str], data: str) -> str:
        if json.loads(data)["kind"] == "Namespace":
            return self._create_namespace(json.loads(data)["metadata"])
        assert "--dry-run=server" in arguments
        refused = {
            "privileged": False,
            "restricted": "securityContext" not in json.loads(data)["spec"],
            "closed": True,
        }[self.level]
        if refused:
            raise _MOD.ClusterError(REFUSED)
        return ""

    def _create_namespace(self, metadata: dict[str, Any]) -> str:
        if metadata["name"] in self.namespaces:
            raise _MOD.ClusterError(f"{metadata['name']} already exists")
        assert metadata["labels"][ENFORCE_LABEL] == "restricted"
        self.namespaces.add(metadata["name"])
        return ""

    def apply(self, _arguments: list[str], data: str) -> str:
        for item in json.loads(data)["items"]:
            assert item["metadata"]["namespace"] == CHECK
            key = (item["kind"].lower(), item["metadata"]["name"])
            self.held[key] = item
            self.created.add(key)
        return ""

    def delete(self, arguments: list[str], _data: None) -> str:
        if arguments[0] == "namespace":
            self.namespaces -= {arguments[2].partition("=")[2]} - self.foreign
            return ""
        kinds = arguments[0].split(",")
        self.held = {
            key: item for key, item in self.held.items() if key[0] not in kinds
        }
        return ""

    def get(self, arguments: list[str], _data: None) -> Any:
        if arguments[0] == "service":
            address = [{"ip": "192.0.2.1"}] if self.entry else []
            return {"status": {"loadBalancer": {"ingress": address}}}
        return {"items": self._pods(arguments[-3].partition("=")[2])}

    def _pods(self, name: str) -> list[dict[str, Any]]:
        def state(code: int | None) -> list[dict[str, Any]]:
            return (
                [] if code is None else [{"state": {"terminated": {"exitCode": code}}}]
            )

        if name == "server" and ("deployment", "check-server") in self.held:
            if not self.starts:
                waiting = {"reason": "ImagePullBackOff", "message": "no such host"}
                return [
                    {"status": {"containerStatuses": [{"state": {"waiting": waiting}}]}}
                ]
            ready = [{"type": "Ready", "status": "True"}]
            address = {"podIP": "10.42.0.9", "hostIP": "192.0.2.10"}
            left = [{"status": {"phase": "Failed"}}] if self.evicted else []
            return [*left, {"status": {**address, "conditions": ready}}]
        if name == "client" and ("job", "check-client") in self.held:
            closed = {
                ("networkpolicy", "check-incoming"),
                ("networkpolicy", "check-outgoing"),
            } <= self.held.keys()
            after = (0 if self.denies else 1) if closed and self.ends else None
            return [
                {
                    "status": {
                        "initContainerStatuses": state(0),
                        "containerStatuses": state(after),
                    }
                }
            ]
        if name == "names" and ("job", "check-names") in self.held:
            return [{"status": self._asked_for_a_name()}]
        if name == "pull" and ("job", "check-pull") in self.held:
            if self.pulls:
                return [{"status": {"containerStatuses": state(0)}}]
            waiting = {"reason": "ErrImagePull", "message": "connection refused"}
            return [
                {"status": {"containerStatuses": [{"state": {"waiting": waiting}}]}}
            ]
        return []

    def _asked_for_a_name(self) -> dict[str, Any]:
        def ended(code: int, message: str = "") -> list[dict[str, Any]]:
            return [{"state": {"terminated": {"exitCode": code, "message": message}}}]

        spec = self.held["job", "check-names"]["spec"]["template"]["spec"]
        asked = spec["initContainers"][0]["command"][-3:]
        service = self.held["service", "check-names"]["metadata"]
        name = f"{service['name']}.{CHECK}.svc.{self.domain}"
        if asked != ["found", name, self.resolver]:
            given = (
                f"search {CHECK}.svc.{self.domain} svc.{self.domain} {self.domain}\n"
                f"nameserver {self.resolver}\n"
            )
            return {"initContainerStatuses": ended(_MOD.UNREACHED, given)}
        closed = self.held.get(("networkpolicy", "check-names"))
        if not closed:
            return {"initContainerStatuses": ended(0)}
        (rule,) = closed["spec"]["egress"]
        (target,) = rule["to"]
        open_way = target["podSelector"]["matchLabels"] == {"k8s-app": self.dns}
        found = 0 if open_way else _MOD.UNREACHED
        after = found if self.denies else _MOD.NOT_CLOSED
        return {"initContainerStatuses": ended(0), "containerStatuses": ended(after)}


def _tried(
    cluster: Customer,
    image: str = PUSHED,
    access: str = "",
    closed: tuple[str, ...] = CLOSED,
    tests: tuple[str, ...] = (),
) -> list[str]:
    probe = _MOD.Probe(cluster, CHECK, "busybox:1.38", "", 0)
    with mock.patch("time.sleep"):
        return _MOD.tried(probe, image, access, NAMING, closed, tests)


class TestProbe(unittest.TestCase):
    def _lacks(self, cluster: Customer, *parts: str) -> None:
        missing = _tried(cluster)
        self.assertEqual(1, len(missing), missing)
        for part in parts:
            self.assertIn(part, missing[0])
        self.assertEqual({}, cluster.held)

    def test_a_cluster_with_everything_lacks_nothing(self) -> None:
        cluster = Customer()
        self.assertEqual([], _tried(cluster))
        self.assertEqual({}, cluster.held)
        self.assertIn(("networkpolicy", "check-incoming"), cluster.created)
        self.assertIn(("networkpolicy", "check-outgoing"), cluster.created)

    def test_policies_that_do_not_deny_are_named(self) -> None:
        missing = _tried(Customer(denies=False))
        self.assertEqual(2, len(missing), missing)
        self.assertIn("NetworkPolicy", missing[0])
        self.assertEqual(
            "names: not tried, because the cluster enforces no policy", missing[1]
        )

    def test_another_address_for_names_is_named_with_its_value(self) -> None:
        self._lacks(
            Customer(resolver="10.96.0.10"),
            "names: ",
            f"NETWORK_KUBERNETES_DNS_RESOLVER is {RESOLVER}, this cluster uses 10.96.0.10",
        )

    def test_another_domain_is_named_with_its_value(self) -> None:
        missing = _tried(Customer(domain="k8s.example"))
        self.assertEqual(1, len(missing), missing)
        self.assertIn(
            f"NETWORK_KUBERNETES_DOMAIN is {DOMAIN}, this cluster uses k8s.example",
            missing[0],
        )
        self.assertNotIn("RESOLVER", missing[0])

    def test_other_pods_behind_that_address_are_named(self) -> None:
        self._lacks(Customer(dns="node-local-dns"), "names", "KUBERNETES_DNS_RULE")

    def test_an_address_beside_the_closed_ranges_is_named(self) -> None:
        for closed, address in (
            (("10.43.0.0/16", "192.0.2.0/24"), "10.42.0.9, the address of a pod"),
            (("10.42.0.0/16", "10.43.0.0/16"), "192.0.2.10, the address of a server"),
        ):
            with self.subTest(closed=closed):
                missing = _tried(Customer(), closed=closed)
                self.assertEqual(1, len(missing), missing)
                self.assertIn(f"CLOSED_CIDRS leaves out {address}", missing[0])

    def test_a_pod_without_an_address_stops_no_test(self) -> None:
        cluster = Customer(evicted=True)
        self.assertEqual([], _tried(cluster))
        self.assertEqual({}, cluster.held)

    def test_a_test_without_an_end_is_no_policy_that_fails(self) -> None:
        self._lacks(Customer(ends=False), "network policies", "did not end in time")

    def test_every_test_beside_a_pod_that_does_not_start_is_named(self) -> None:
        reason = "not tried, the test pod did not start: ImagePullBackOff: no such host"
        self.assertEqual(
            [
                f"{topic}: {reason}"
                for topic in ("network policies", "names", "closed ranges")
            ],
            _tried(Customer(starts=False)),
        )

    def test_a_missing_way_in_is_named(self) -> None:
        self._lacks(Customer(entry=False), "way in from outside", "LoadBalancer")

    def test_a_registry_no_pod_can_pull_from_is_named(self) -> None:
        self._lacks(Customer(pulls=False), "cannot pull", PUSHED, "connection refused")

    def test_a_registry_with_a_password_gets_it_as_a_secret(self) -> None:
        cluster = Customer()
        self.assertEqual([], _tried(cluster, access='{"auths": {}}'))
        self.assertIn(("secret", "check-pull"), cluster.created)
        self.assertEqual({}, cluster.held)

    def test_nothing_is_pulled_without_a_pushed_image(self) -> None:
        cluster = Customer(pulls=False)
        self.assertEqual([], _tried(cluster, image=""))
        self.assertNotIn(("job", "check-pull"), cluster.created)

    def test_a_level_that_is_not_enforced_is_named(self) -> None:
        self._lacks(Customer(level="privileged"), "pod security", "not enforced")

    def test_a_cluster_that_refuses_an_app_is_named(self) -> None:
        self._lacks(Customer(level="closed"), "pod security", "rights of an app")

    def test_everything_that_fails_stands_in_one_list(self) -> None:
        missing = _tried(Customer(denies=False, entry=False, pulls=False))
        self.assertEqual(
            ["network policies", "names", "way in from outside", "registry"],
            [line.partition(":")[0] for line in missing],
        )

    def _breaks_off(self, test: str, cluster: Customer) -> list[str]:
        broken = mock.Mock(side_effect=_MOD.ClusterError("quota exceeded"))
        with mock.patch.object(_MOD.Probe, test, broken):
            return _tried(cluster)

    def test_a_test_that_breaks_off_is_a_line_and_the_others_go_on(self) -> None:
        cluster = Customer(pulls=False)
        missing = self._breaks_off("entry", cluster)
        self.assertEqual(2, len(missing), missing)
        self.assertEqual("way in from outside: quota exceeded", missing[0])
        self.assertIn("cannot pull", missing[1])
        self.assertEqual({}, cluster.held)

    def test_objects_the_cluster_does_not_remove_are_named(self) -> None:
        missing = self._breaks_off("clear", Customer())
        self.assertIn("test objects of this check: quota exceeded", missing)


class TestOneTest(unittest.TestCase):
    def test_only_the_named_test_runs(self) -> None:
        cluster = Customer(denies=False, entry=False, resolver="10.96.0.10")
        missing = _tried(cluster, tests=("network policies",))
        self.assertEqual(1, len(missing), missing)
        self.assertIn("NetworkPolicy", missing[0])
        self.assertEqual({}, cluster.held)

    def _apart(self, cluster: Customer) -> tuple[list[str], list[set[str]]]:
        seen: list[set[str]] = []

        def test() -> list[str]:
            seen.append(set(cluster.namespaces))
            return ["a line"]

        probe = _MOD.Probe(cluster, CHECK, "busybox:1.38", "", 0)
        return _MOD.apart(probe, test), seen

    def test_the_namespace_exists_only_during_the_test(self) -> None:
        cluster = Customer()
        self.assertEqual((["a line"], [{CHECK}]), self._apart(cluster))
        self.assertEqual(set(), cluster.namespaces)

    def test_the_namespace_of_a_check_that_broke_off_is_made_anew(self) -> None:
        cluster = Customer()
        cluster.namespaces = {CHECK}
        self.assertEqual((["a line"], [{CHECK}]), self._apart(cluster))
        self.assertEqual(set(), cluster.namespaces)

    def test_a_namespace_of_somebody_else_stays(self) -> None:
        cluster = Customer()
        cluster.namespaces = cluster.foreign = {CHECK}
        missing, seen = self._apart(cluster)
        self.assertIn("already exists", missing[0])
        self.assertEqual([], seen)
        self.assertEqual({CHECK}, cluster.namespaces)


if __name__ == "__main__":
    unittest.main()
