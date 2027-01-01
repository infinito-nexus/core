# covers: default.env library/kubernetes_cluster.py library/kubernetes_probe.py roles/svc-k8s-api/files/rights.yaml utils/kubernetes/cluster.py utils/kubernetes/probe/objects.py utils/kubernetes/probe/pods.py utils/kubernetes/ranges.py
"""The proof of the lab takes one thing after the other away from a cluster.

The stand-in below holds what the administrator applies, and the real modules of
the check read it. So a text the proof waits for is one the check does say.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path
from typing import Any

from cli.administration.inventory.validate.topology import (
    validate_kubernetes_topology,
)
from plugins.lookup.container_dns import resolve_container_dns
from tests.utils.kubernetes_modules import load_module
from utils import PROJECT_ROOT
from utils.cache.yaml import (
    dump_yaml,
    dump_yaml_str,
    load_yaml_all_str,
    load_yaml_any,
    load_yaml_str,
)
from utils.env.parser import parse_static_env
from utils.kubernetes.model import namespace_labels
from utils.tests.kubernetes import customer
from utils.tests.kubernetes.matrix import lab_variables

CLUSTER = load_module("kubernetes_cluster")
PROBE = load_module("kubernetes_probe")
APP = "svc-ai-tika"
ENV = {
    **parse_static_env(PROJECT_ROOT / "default.env"),
    "INFINITO_SWARM_DB_TOPOLOGY": "ha",
    "MGR": "t-mgr",
    "BACKUP_NODE": "t-bkp",
}
ENV |= {
    "MGR_IP": ENV["INFINITO_SWARM_MGR_IP"],
    "BACKUP_IP": ENV["INFINITO_SWARM_BACKUP_IP"],
}
NAMESPACES = "---\n".join(
    dump_yaml_str(item)
    for item in (
        {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {"name": APP, "labels": namespace_labels(APP)},
        },
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "RoleBinding",
            "metadata": {"name": customer.ACCOUNT, "namespace": APP},
            "roleRef": {"kind": "ClusterRole", "name": customer.ACCOUNT},
        },
    )
)


class Lab:
    """A cluster with the objects its administrator applied."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.said: list[str] = []

    def _items(self, text: str) -> dict[tuple[str, str, str], dict[str, Any]]:
        found = {}
        for document in load_yaml_all_str(text):
            for item in document.get("items", [document]):
                named = item["metadata"]
                key = (item["kind"].lower(), named.get("namespace", ""), named["name"])
                found[key] = item
        return found

    def on(self, node: str, *argv: str, given: str = "") -> str:
        if argv[0] == "cat":
            return NAMESPACES if argv[1] == customer.NAMESPACES_FILE else ""
        if argv[0] == "nft":
            return ""
        verb, *rest = argv[1:]
        if verb == "apply":
            self.objects |= self._items(given)
        elif verb == "delete" and given:
            for key in self._items(given):
                del self.objects[key]
        elif verb == "delete" and rest[0] == "rolebinding":
            del self.objects["rolebinding", rest[-1], rest[1]]
        elif verb == "label":
            label, value = rest[2].split("=")
            old = self.objects["namespace", "", rest[1]]
            labels = {**old["metadata"]["labels"], label: value}
            changed = {**old, "metadata": {**old["metadata"], "labels": labels}}
            self.objects["namespace", "", rest[1]] = changed
        return "answer\n"

    def _rules(self, namespace: str) -> list[dict[str, Any]]:
        bindings = [
            (item["roleRef"], space)
            for (kind, space, _name), item in self.objects.items()
            if kind == "clusterrolebinding"
            or (kind == "rolebinding" and space == namespace)
        ]
        return [
            rule
            for role, space in bindings
            for rule in self.objects[
                role["kind"].lower(),
                space if role["kind"] == "Role" else "",
                role["name"],
            ]["rules"]
        ]

    def kubectl(self, arguments: list[str], data: str | None = None) -> str:
        if arguments[0] == "version":
            return json.dumps({"serverVersion": {"gitVersion": "v1.37.4+k3s1"}})
        if arguments[0] == "create":
            space = json.loads(data or "")["spec"]["namespace"]
            return json.dumps({"status": {"resourceRules": self._rules(space)}})
        if arguments[1] == "storageclass":
            return json.dumps({"items": [{"metadata": {"name": "local-path"}}]})
        found = self.objects.get(("namespace", "", arguments[2]))
        return json.dumps(found) if found else ""

    def _holds(self, kind: str) -> bool:
        return (kind, customer.CHECK_NAMESPACE, "lab-proof") in self.objects

    def check(self, _folder: str, values: dict[str, Any]) -> tuple[int, str]:
        classes = {**customer.VALUES, **values}["KUBERNETES_STORAGE_CLASSES"]
        found = CLUSTER.check(
            self.kubectl,
            {
                "namespaces": {APP: namespace_labels(APP)},
                "check_namespace": customer.CHECK_NAMESPACE,
                "minimum_version": values.get("K8S_API_MINIMUM_VERSION", "1.35"),
                "storage_classes": classes,
                "runtimes": {},
                "push_error": "",
                "pids_limit": 1,
            },
        )
        missing = found["missing"]
        if found["usable"]:
            probe = PROBE.Probe(self.probed, customer.CHECK_NAMESPACE, "image", "", 0)
            with (
                mock.patch.object(probe, "server", return_value="10.42.0.9"),
                mock.patch.object(probe, "level", return_value=None),
                mock.patch.object(probe, "names", return_value=None),
                mock.patch.object(
                    probe, "closed", return_value=int(self._holds("networkpolicy"))
                ),
            ):
                closed = ("10.42.0.0/16",)
                missing = missing + PROBE.tried(probe, "", "", {}, closed, ())
        self.said.append("; ".join(missing))
        return int(bool(missing)), self.said[-1]

    def probed(self, arguments: list[str], data: str | None = None) -> str:
        if arguments[0] == "apply" and self._holds("resourcequota"):
            raise PROBE.ClusterError("exceeded quota: lab-proof")
        address = {"loadBalancer": {"ingress": [{"ip": "192.0.2.1"}]}}
        return json.dumps({"status": address, "items": []})


class TestProve(unittest.TestCase):
    def prove(self, lab: Lab, **patches: Any) -> None:
        with (
            mock.patch.dict(os.environ, ENV),
            mock.patch.object(customer, "on", lab.on),
            mock.patch.object(customer, "check", patches.get("check", lab.check)),
            mock.patch.object(customer, "write_inventory", return_value="/customer"),
        ):
            self.assertEqual("/customer", customer.prove(APP, "/inv"))

    def test_the_check_names_each_thing_that_is_taken_away(self):
        lab = Lab()
        self.prove(lab)
        first, ready, *rest = lab.said
        self.assertIn(f"namespace: '{APP}' does not exist", first)
        self.assertEqual("", ready)
        for taken, said in zip(customer.everything_taken(APP), rest, strict=True):
            with self.subTest(taken=taken.name):
                self.assertTrue(said.startswith(taken.expected), said)

    def test_everything_is_given_back_before_the_deploy(self):
        lab = Lab()
        self.prove(lab)
        self.assertEqual((0, ""), lab.check("", {}))

    def test_a_check_that_misses_something_stops_the_proof(self):
        for taken in customer.everything_taken(APP):
            lab = Lab()

            def silent(folder, values, taken=taken, lab=lab):
                code, said = lab.check(folder, values)
                return (0, "") if taken.expected in said else (code, said)

            with (
                self.subTest(taken=taken.name),
                self.assertRaisesRegex(SystemExit, f"without {taken.name}"),
            ):
                self.prove(lab, check=silent)

    def test_a_check_that_refuses_the_prepared_cluster_stops_the_proof(self):
        first = (
            f"namespace: '{APP}' does not exist, or the deploy account holds no right "
            "in it; apply namespaces.yaml"
        )
        with self.assertRaisesRegex(SystemExit, "everything of the guide"):
            self.prove(Lab(), check=lambda *_: (2, first))


class TestInventory(unittest.TestCase):
    def test_one_host_outside_the_cluster_deploys_the_apps_of_the_round(self):
        hosts = {"t-mgr": {}}
        groups = (APP, "svc-k3s-member", "svc-k3s-server")
        children = {group: {"hosts": hosts} for group in groups}
        with tempfile.TemporaryDirectory() as folder:
            inv_dir = Path(folder) / "inv"
            dump_yaml(inv_dir / "devices.yml", {"all": {"children": children}})
            lab = {
                "applications": {APP: {}},
                "NETWORK_DOCKER_ADDRESS_POOLS": [{"base": "10.208.0.0/12", "size": 24}],
                **lab_variables(ENV),
            }
            dump_yaml(inv_dir / "host_vars" / "t-mgr.yml", lab)
            target = customer.write_inventory(str(inv_dir), "the access file", ENV)
            devices = load_yaml_any(f"{target}/devices.yml")["all"]["children"]
            path = Path(target) / "host_vars" / "t-bkp.yml"
            variables, mode = load_yaml_any(str(path)), path.stat().st_mode & 0o777
            self.assertEqual([], validate_kubernetes_topology(target))
        self.assertEqual({APP, "svc-k8s-api"}, set(devices))
        self.assertEqual(
            {"t-bkp"}, {host for group in devices.values() for host in group["hosts"]}
        )
        self.assertEqual(0o600, mode)
        self.assertEqual({APP, "svc-k8s-api"}, set(variables["applications"]))
        closed = variables["NETWORK_KUBERNETES_CLOSED_CIDRS"]
        self.assertIn(f"{ENV['INFINITO_SWARM_WRK1_IP']}/32", closed)
        self.assertEqual(6, len(closed))
        self.assertEqual([], resolve_container_dns(variables))

    def test_the_access_file_names_one_cluster_and_the_token(self):
        file = load_yaml_str(customer.access_file("https://192.0.2.1", "Q0E=", "word"))
        (cluster,), (user,), (context,) = (
            file["clusters"],
            file["users"],
            file["contexts"],
        )
        self.assertEqual("Q0E=", cluster["cluster"]["certificate-authority-data"])
        self.assertEqual("word", user["user"]["token"])
        self.assertEqual(context["name"], file["current-context"])
        self.assertEqual(
            (cluster["name"], user["name"]),
            (context["context"]["cluster"], context["context"]["user"]),
        )


class TestCommands(unittest.TestCase):
    def test_a_line_of_the_check_is_found_through_the_quoting_of_yaml(self):
        out = "msg:\n- 'storage: the class ''gone'' for\n  replicated volumes'\n"
        done = subprocess.CompletedProcess([], 2, out, "")
        with (
            mock.patch.object(customer.subprocess, "run", return_value=done),
            mock.patch("builtins.print"),
        ):
            code, said = customer.check("/customer", {})
        self.assertEqual(2, code)
        self.assertIn("storage: the class 'gone' for replicated volumes", said)

    def test_a_command_that_fails_on_a_node_stops_the_proof(self):
        done = subprocess.CompletedProcess([], 1, "", "connection refused")
        with (
            mock.patch.object(customer.subprocess, "run", return_value=done),
            self.assertRaisesRegex(SystemExit, "failed on t-mgr: connection refused"),
        ):
            customer.on("t-mgr", "kubectl", "apply")


if __name__ == "__main__":
    unittest.main()
