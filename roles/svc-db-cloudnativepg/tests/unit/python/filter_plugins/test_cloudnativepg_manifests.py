# covers: roles/svc-db-cloudnativepg/filter_plugins/cloudnativepg_manifests.py
from __future__ import annotations

import importlib.util
import unittest
from typing import Any

from utils import PROJECT_ROOT
from utils.cache.yaml import dump_yaml_str

_SPEC = importlib.util.spec_from_file_location(
    "svc_db_cloudnativepg_manifests",
    str(
        PROJECT_ROOT
        / "roles/svc-db-cloudnativepg/filter_plugins/cloudnativepg_manifests.py"
    ),
)
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)

ROLE = "svc-db-operator"
PLACED = ("ConfigMap", "Deployment", "Service", "ServiceAccount")
ALL = ["create", "delete", "get", "list", "patch", "update", "watch"]
SETTINGS = {
    "role": ROLE,
    "image": "operator:2",
    "replicas": 2,
    "cpus": "0.5",
    "mem_limit": "512m",
    "mem_reservation": "128m",
    "engines": ["svc-db-x", "svc-db-y"],
    "node_loss_seconds": 60,
    "webhook_port": 9443,
    "api_port": 6443,
    "status_port": 8000,
    "closed_ranges": ["192.0.2.10"],
    "dns_rule": {"ports": [{"port": 53, "protocol": "UDP"}]},
}


def _named(kind: str, name: str, **fields: Any) -> dict[str, Any]:
    metadata = {"name": name}
    if kind in PLACED:
        metadata["namespace"] = "cnpg-system"
    return {"apiVersion": "v1", "kind": kind, "metadata": metadata, **fields}


def _rule(*resources: str, verbs: list[str] | None = None) -> dict[str, Any]:
    return {"apiGroups": [""], "resources": list(resources), "verbs": verbs or ALL}


def _hook(kind: str) -> dict[str, Any]:
    service = {"name": "cnpg-webhook", "namespace": "cnpg-system"}
    return _named(kind, "cnpg-hook", webhooks=[{"clientConfig": {"service": service}}])


def _release() -> str:
    marks = {"app.kubernetes.io/name": "cloudnative-pg"}
    manager = {
        "name": "manager",
        "image": "operator:1",
        "env": [{"name": "OPERATOR_IMAGE_NAME", "value": "operator:1"}],
    }
    documents = [
        _named("Namespace", "cnpg-system"),
        _named("CustomResourceDefinition", "clusters.postgresql.cnpg.io"),
        _named("ServiceAccount", "cnpg-manager"),
        _named("ConfigMap", "cnpg-settings"),
        _named("Service", "cnpg-webhook"),
        _named(
            "ClusterRole",
            "cnpg-manager",
            rules=[
                _rule("configmaps", "secrets", "services"),
                _rule("deployments", verbs=["create", "get", "list"]),
                _rule("nodes", verbs=["get", "list", "watch"]),
                _rule("mutatingwebhookconfigurations", verbs=["get", "patch"]),
                _rule("clusters"),
            ],
        ),
        _named("ClusterRole", "cnpg-cluster-editor", rules=[_rule("clusters")]),
        _hook("MutatingWebhookConfiguration"),
        _hook("ValidatingWebhookConfiguration"),
        _named(
            "Deployment",
            "cnpg-controller-manager",
            spec={
                "replicas": 1,
                "selector": {"matchLabels": marks},
                "template": {
                    "metadata": {"labels": dict(marks)},
                    "spec": {"containers": [manager]},
                },
            },
        ),
    ]
    return "---\n".join(dump_yaml_str(item) for item in documents)


def _allowed(items: list[dict[str, Any]], kind: str) -> dict[str, set[str]]:
    (role,) = [item for item in items if item["kind"] == kind]
    found: dict[str, set[str]] = {}
    for rule in role["rules"]:
        for resource in rule["resources"]:
            found.setdefault(resource, set()).update(rule["verbs"])
    return found


class TestOperator(unittest.TestCase):
    def setUp(self) -> None:
        self.manifests = _MOD.cloudnativepg_manifests(_release(), SETTINGS)
        self.base = self.manifests["base"]

    def test_no_secret_is_readable_in_the_whole_cluster(self) -> None:
        everywhere = _allowed(self.base, "ClusterRole")
        self.assertEqual({"nodes", "mutatingwebhookconfigurations"}, set(everywhere))

    def test_only_its_own_webhooks_can_be_changed(self) -> None:
        (role,) = [item for item in self.base if item["kind"] == "ClusterRole"]
        (rule,) = [r for r in role["rules"] if "patch" in r["verbs"]]
        self.assertEqual({"cnpg-hook"}, set(rule["resourceNames"]))

    def test_its_own_namespace_is_read_and_only_its_records_are_written(self) -> None:
        own = _allowed(self.base, "Role")
        self.assertEqual(set(ALL), own["secrets"])
        self.assertEqual({"get", "list", "watch"}, own["services"])
        self.assertEqual({"get", "list"}, own["deployments"])
        self.assertNotIn("clusters", own)

    def test_every_object_moves_into_the_namespace_of_the_role(self) -> None:
        text = dump_yaml_str(self.manifests)
        self.assertNotIn("cnpg-system", text)

    def test_the_kinds_exist_before_the_program_starts(self) -> None:
        kinds = [[item["kind"] for item in wave] for wave in self.manifests["waves"]]
        self.assertEqual([["CustomResourceDefinition"], ["Deployment"]], kinds)

    def test_both_copies_run_on_servers_of_their_own_with_one_image(self) -> None:
        deployment = self.manifests["waves"][1][0]["spec"]
        pod = deployment["template"]["spec"]
        (manager,) = pod["containers"]
        (apart,) = pod["affinity"]["podAntiAffinity"][
            "requiredDuringSchedulingIgnoredDuringExecution"
        ]
        env = {entry["name"]: entry["value"] for entry in manager["env"]}
        self.assertEqual(2, deployment["replicas"])
        self.assertEqual(
            deployment["selector"]["matchLabels"],
            apart["labelSelector"]["matchLabels"],
        )
        self.assertEqual(manager["image"], env["OPERATOR_IMAGE_NAME"])
        self.assertEqual("svc-db-x,svc-db-y", env["WATCH_NAMESPACE"])


class TestRights(unittest.TestCase):
    def setUp(self) -> None:
        self.base = _MOD.cloudnativepg_rights(_release(), ROLE, "svc-db-x")["base"]

    def test_the_operator_gets_no_right_beyond_the_namespace_of_the_engine(
        self,
    ) -> None:
        kinds = [item["kind"] for item in self.base]
        self.assertEqual(["Namespace", "Role", "RoleBinding"], kinds)
        self.assertEqual("svc-db-x", self.base[1]["metadata"]["namespace"])
        self.assertNotIn("nodes", _allowed(self.base, "Role"))

    def test_the_account_of_the_operator_holds_them(self) -> None:
        (subject,) = self.base[2]["subjects"]
        self.assertEqual(ROLE, subject["namespace"])

    def test_the_deploy_of_the_engine_leaves_them_alone(self) -> None:
        for item in self.base[1:]:
            self.assertEqual(ROLE, item["metadata"]["labels"]["infinito.nexus/part"])


if __name__ == "__main__":
    unittest.main()
