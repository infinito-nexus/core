# covers: roles/svc-db-cloudnativepg/** roles/svc-db-postgres/** roles/svc-k3s-member/meta/services.yml roles/sys-svc-compose/meta/services.yml plugins/lookup/network_consumers.py utils/roles/db/cloudnativepg/** utils/roles/db/faults/__main__.py
from __future__ import annotations

import json
import re
import unittest
from typing import Any

from ansible.template import trust_as_template

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.kubernetes.stack import PART_LABEL
from utils.modes import KUBERNETES
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from ._render import _templar

ROLE = "svc-db-postgres"
MEMBER = "svc-k3s-member"
DEFAULT_RECEIVER_RETRY_MS = 5000
DEFAULT_LEASE_RETRY_SECONDS = 2
ENGINE = (
    "{{ application_id | postgres_engine_manifests("
    "POSTGRES_CLUSTER_SETTINGS | combine({'held': [], 'pods': [], 'lost': []})) }}"
)
CONSUMER = "{{ application_id | postgres_consumer_manifests(POSTGRES_CLUSTER, app) }}"
APP = {
    "application": "web-app-fider",
    "username": "fider",
    "password": "fixture",
    "database": "fider",
    "extensions": [],
}


def _value(text: str, **variables: Any) -> Any:
    templar = _templar(ROLE, 0, KUBERNETES)
    given = templar.available_variables
    addresses = {"all_ipv4_addresses": ["192.0.2.10"], "all_ipv6_addresses": []}
    facts = {**given["ansible_facts"], **addresses}
    templar.available_variables = {
        **given,
        "IS_KUBERNETES_MODE": True,
        "hostvars": {
            host: {**values, "ansible_facts": facts}
            for host, values in given["hostvars"].items()
        },
        **variables,
    }
    return templar.template(trust_as_template(text))


def _rendered(text: str, **variables: Any) -> dict[tuple[str, str], dict[str, Any]]:
    found = _value(text, **variables)
    items = [*found["base"], *(item for wave in found["waves"] for item in wave)]
    return {(item["kind"], item["metadata"]["name"]): item for item in items}


def _tasks(name: str) -> list[dict[str, Any]]:
    return load_yaml_any(str(PROJECT_ROOT / "roles" / ROLE / "tasks" / name))


def _server(name: str, version: str) -> dict[str, Any]:
    return {
        "kind": "Node",
        "metadata": {"name": name},
        "spec": {},
        "status": {
            "conditions": [{"type": "Ready", "status": "True"}],
            "nodeInfo": {"kubeletVersion": f"v{version}.0"},
        },
    }


class TestPostgresCluster(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = _rendered(ENGINE)
        (config,) = [
            item["data"]["haproxy.cfg"]
            for (kind, _name), item in cls.engine.items()
            if kind == "ConfigMap" and "haproxy.cfg" in item["data"]
        ]
        cls.config = config

    def _ingress(self, name: str) -> list[dict[str, Any]]:
        return self.engine["NetworkPolicy", name]["spec"]["ingress"]

    def test_the_proxy_looks_for_every_instance_under_its_service(self) -> None:
        match = re.search(
            r"server-template \S+ (\d+) ([^:\s]+):(\d+) check port (\d+)", self.config
        )
        count, host, port, status = match.groups()
        service = host.partition(".")[0]
        spec = self.engine["Cluster", "postgres"]["spec"]
        self.assertEqual(spec["instances"], int(count))
        self.assertIn(("Service", service), self.engine)
        self.assertEqual(
            {int(port), int(status)},
            {item["port"] for item in self._ingress("instances")[0]["ports"]},
        )

    def test_the_proxy_answers_where_the_cluster_asks_whether_it_lives(self) -> None:
        pod = self.engine["DaemonSet", "proxy"]["spec"]["template"]["spec"]
        (container,) = pod["containers"]
        ready = container["readinessProbe"]["httpGet"]["port"]
        self.assertIn(f"bind :{ready}\n", self.config)

    def test_only_the_apps_with_a_postgres_get_in(self) -> None:
        (rule,) = self._ingress("consumers")
        (source,) = rule["from"]
        (names,) = source["namespaceSelector"]["matchExpressions"]
        self.assertIn("web-app-fider", names["values"])
        self.assertNotIn("svc-ai-tika", names["values"])

    def test_an_instance_takes_part_in_a_move_sooner_than_by_default(self) -> None:
        spec = self.engine["Cluster", "postgres"]["spec"]
        parameters = spec["postgresql"]["parameters"]
        receiver = int(parameters["wal_retrieve_retry_interval"].removesuffix("ms"))
        lease = spec["primaryLease"]["retryPeriodSeconds"]
        self.assertLess(receiver, DEFAULT_RECEIVER_RETRY_MS)
        self.assertLess(lease, DEFAULT_LEASE_RETRY_SECONDS)

    def test_a_new_name_is_refused_while_another_cluster_holds_the_data(self) -> None:
        (lacks,) = [
            task["vars"]["postgres_cluster_lacks"]
            for task in _tasks("06_kubernetes.yml")
            if "postgres_cluster_lacks" in task.get("vars", {})
        ]
        version = _value("{{ POSTGRES_OPERATOR_VERSIONS | first }}")
        chosen = _value("{{ POSTGRES_CLUSTER.storage_class }}")
        storage = {"kind": "StorageClass", "metadata": {"name": chosen}}
        servers = [*(_server(name, version) for name in "abc"), storage]
        image = _value("{{ POSTGRES_CLUSTER_SETTINGS.image }}")
        volume = self.engine["Cluster", "postgres"]["spec"]["storage"]
        for names, refused in (
            (["postgres"], 0),
            (["older"], 1),
            (["older", "postgres"], 0),
        ):
            with self.subTest(names):
                found = _value(
                    lacks,
                    postgres_clusters=[
                        {
                            "metadata": {"name": name},
                            "spec": {"imageName": image, "storage": volume},
                        }
                        for name in names
                    ],
                    postgres_cluster_servers=servers,
                )
                self.assertEqual(refused, len(found), found)

    def _version(self, servers: list[dict[str, Any]], *names: str) -> tuple[int, bool]:
        """
        Args:
            servers: what the cluster lists beside the storage class.
            names: the clusters that hold data already.

        Returns:
            How many reasons stop the deploy, and whether it warns.
        """
        chosen = _value("{{ POSTGRES_CLUSTER.storage_class }}")
        given = {
            "postgres_cluster_servers": [
                *servers,
                {"kind": "StorageClass", "metadata": {"name": chosen}},
            ],
            "postgres_clusters": [
                {**self.engine["Cluster", "postgres"], "metadata": {"name": name}}
                for name in names
            ],
        }
        tasks = _tasks("06_kubernetes.yml")
        (lacks,) = [
            task["vars"]["postgres_cluster_lacks"]
            for task in tasks
            if "postgres_cluster_lacks" in task.get("vars", {})
        ]
        (warns,) = [
            task["when"]
            for task in tasks
            if "postgres_version_gaps" in str(task.get("ansible.builtin.debug"))
        ]
        return (
            len(_value(lacks, **given)),
            all(_value(f"{{{{ {word} }}}}", **given) for word in warns),
        )

    def test_a_new_kubernetes_stops_the_first_deploy_only(self) -> None:
        servers = [_server(name, "9.99") for name in "abc"]
        self.assertEqual((1, False), self._version(servers))
        self.assertEqual((0, True), self._version(servers, "postgres"))

    def test_the_operator_supports_the_kubernetes_this_repository_installs(
        self,
    ) -> None:
        installed = load_yaml_any(
            str(PROJECT_ROOT / "roles" / MEMBER / ROLE_FILE_META_SERVICES)
        )["member"]["version"]
        release = ".".join(installed.lstrip("v").split(".")[:2])
        servers = [_server(name, release) for name in "abc"]
        self.assertEqual((0, False), self._version(servers))
        self.assertEqual((0, False), self._version(servers, "postgres"))

    def test_a_deploy_goes_on_with_what_runs_while_a_server_is_lost(self) -> None:
        (task,) = [
            task for task in _tasks("06_kubernetes.yml") if "kubernetes_engine" in task
        ]
        running = self.engine["Cluster", "postgres"]
        text = _value(
            task["kubernetes_engine"]["manifests"],
            postgres_image="engine:new",
            postgres_clusters=[{**running, "status": {"readyInstances": 2}}],
            postgres_pods=[],
            postgres_lost=["c"],
            POSTGRES_MAX_CONNECTIONS=7,
        )
        found = text if isinstance(text, dict) else json.loads(text)
        (cluster,) = [
            item
            for wave in found["waves"]
            for item in wave
            if item["kind"] == "Cluster"
        ]
        self.assertEqual(running["spec"], cluster["spec"])
        for waiting, kept in (([], False), (["the settings"], True)):
            with self.subTest("the files its instances mount", waiting=waiting):
                kinds = _value(
                    task["kubernetes_engine"]["kept"], postgres_waiting=waiting
                )
                self.assertEqual(kept, "ConfigMap" in kinds)

    def test_connections_with_the_password_of_today_stay_open(self) -> None:
        (condition,) = [
            task["when"]
            for task in _tasks("07_kubernetes_consumer.yml")
            if task.get("register") == "postgres_consumer_since"
        ]
        for changed, deleted, stay in (
            ([], [], True),
            (["Database/fider"], [], True),
            ([], ["Database/older"], True),
            (["DatabaseRole/fider"], [], False),
            (["DatabaseRole/fider", "Secret/new"], ["Secret/old"], False),
            ([], ["Secret/old"], False),
        ):
            with self.subTest(changed=changed, deleted=deleted):
                found = _value(
                    f"{{{{ ({condition}) | bool }}}}",
                    postgres_consumer_applied={
                        "changed": bool(changed or deleted),
                        "changed_objects": changed,
                        "deleted_objects": deleted,
                    },
                )
                self.assertEqual(stay, found)

    def test_the_deploy_of_an_app_and_of_the_engine_own_different_objects(self) -> None:
        app = _rendered(CONSUMER, app=APP)
        self.assertFalse(app.keys() & self.engine.keys())
        for item in app.values():
            self.assertEqual("web-app-fider", item["metadata"]["labels"][PART_LABEL])
        for item in self.engine.values():
            self.assertNotIn(PART_LABEL, item["metadata"].get("labels", {}))


if __name__ == "__main__":
    unittest.main()
