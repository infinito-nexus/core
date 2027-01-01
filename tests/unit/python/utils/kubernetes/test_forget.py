# covers: utils/kubernetes/forget.py utils/kubernetes/engines.py utils/kubernetes/servers.py utils/kubernetes/status.py

from __future__ import annotations

import json
import socket
import unittest
from typing import Any

from utils.kubernetes.cluster import ClusterError
from utils.kubernetes.engines import ENGINES, REPLICATED
from utils.kubernetes.forget import forget

SERVERS = ("one", "two", "three")
SPACES = {key: f"svc-db-{key}" for key in REPLICATED}


def ready(state: str) -> dict[str, Any]:
    return {"conditions": [{"type": "Ready", "status": state}]}


class Cluster:
    """
    It holds an instance of each engine on each server. The one on the first
    server took the writes until that server was lost, and the second one does.
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.nodes = [
            {
                "metadata": {"name": name},
                "status": {
                    **ready("True" if name != "one" else "Unknown"),
                    "addresses": [{"type": "InternalIP", "address": "127.0.0.1"}],
                },
            }
            for name in SERVERS
        ]
        self.pods, self.claims, self.volumes = [], [], []
        for key, engine in REPLICATED.items():
            for name in SERVERS:
                marks = {**engine.marks, engine.label: key}
                self.give(SPACES[key], f"{key}-{name}", name, marks)
                if name == "two":
                    self.pods[-1]["metadata"]["labels"].update(engine.writer)
        self.give("web-app-example", "files", "one", {})

    def give(self, space: str, name: str, server: str, marks: dict[str, str]) -> None:
        self.pods.append(
            {
                "metadata": {"name": name, "namespace": space, "labels": {**marks}},
                "spec": {"nodeName": server},
                "status": ready("True"),
            }
        )
        self.claims.append(
            {
                "metadata": {
                    "name": f"data-{name}",
                    "namespace": space,
                    "labels": marks,
                },
                "spec": {"volumeName": f"volume-{name}"},
            }
        )
        rule = {
            "key": "kubernetes.io/hostname",
            "operator": "In",
            "values": [server],
        }
        terms = {"nodeSelectorTerms": [{"matchExpressions": [rule]}]}
        self.volumes.append(
            {
                "metadata": {"name": f"volume-{name}"},
                "spec": {"nodeAffinity": {"required": terms}},
            }
        )

    def __call__(self, *words: str) -> str:
        if words[0] != "get":
            self.calls.append(words)
            return ""
        items = {
            "nodes": self.nodes,
            "pods": self.pods,
            "persistentvolumeclaims": self.claims,
            "persistentvolumes": self.volumes,
        }[words[1]]
        return json.dumps({"items": items})

    def removed(self) -> list[tuple[str, str]]:
        return [(kind, name) for _delete, kind, name, *_more in self.calls]


class TestForget(unittest.TestCase):
    def setUp(self) -> None:
        self.cluster = Cluster()
        self.said: list[str] = []
        with socket.create_server(("127.0.0.1", 0)) as closed:
            self.port = closed.getsockname()[1]

    def forget(self, name: str = "one") -> None:
        forget(self.cluster, name, self.port, self.said.append)

    def assert_refused(self, words: str, name: str = "one") -> None:
        with self.assertRaisesRegex(ClusterError, words):
            self.forget(name)
        self.assertEqual([], self.cluster.calls)

    def test_a_lost_server_goes_with_every_instance_on_it_and_nothing_else(
        self,
    ) -> None:
        self.forget()
        self.assertEqual(
            {
                ("persistentvolumeclaim", "data-mariadb-one"),
                ("persistentvolumeclaim", "data-openldap-one"),
                ("persistentvolumeclaim", "data-postgres-one"),
                ("persistentvolumeclaim", "data-redis-one"),
                ("pod", "mariadb-one"),
                ("pod", "openldap-one"),
                ("pod", "postgres-one"),
                ("pod", "redis-one"),
                ("node", "one"),
            },
            {*self.cluster.removed()},
        )
        spaces = {
            name: more[0] for _delete, _kind, name, *more in self.cluster.calls[:-1]
        }
        self.assertEqual("--namespace=svc-db-mariadb", spaces["mariadb-one"])
        self.assertEqual("--namespace=svc-db-postgres", spaces["data-postgres-one"])

    def test_the_server_goes_last_so_that_a_broken_run_can_run_again(self) -> None:
        self.forget()
        self.assertEqual(("node", "one"), self.cluster.removed()[-1])

    def test_a_server_kubernetes_calls_ready_stays(self) -> None:
        self.assert_refused("calls two ready", "two")

    def test_a_server_whose_ssh_port_answers_stays(self) -> None:
        with socket.create_server(("127.0.0.1", 0)) as open_port:
            self.port = open_port.getsockname()[1]
            self.assert_refused("one answers on 127.0.0.1")

    def test_a_server_with_the_only_complete_instance_stays(self) -> None:
        for key, engine in ENGINES.items():
            (writer,) = [
                pod
                for pod in self.cluster.pods
                if pod["metadata"]["name"] == f"{key}-two"
            ]
            marks = {**engine.marks, engine.label: key}
            for change in (
                {"status": ready("False")},
                {"spec": {"nodeName": "one"}},
                {"metadata": {**writer["metadata"], "labels": marks}},
                {"metadata": {**writer["metadata"], "deletionTimestamp": "now"}},
                {"metadata": {**writer["metadata"], "namespace": "elsewhere"}},
            ):
                with self.subTest(engine=key, change=change):
                    before = dict(writer)
                    writer.update(change)
                    self.assert_refused(f"{SPACES[key]} has no writer")
                    writer.update(before)

    def test_a_redis_that_no_other_server_has_ready_stays(self) -> None:
        others = [
            pod
            for pod in self.cluster.pods
            if pod["metadata"]["name"] in ("redis-two", "redis-three")
        ]
        for pod in others:
            pod["status"] = ready("False")
        self.assert_refused("svc-db-redis has no writer")
        others[1]["status"] = ready("True")
        self.forget()
        self.assertIn(("pod", "redis-one"), self.cluster.removed())

    def test_a_server_nobody_knows_is_named(self) -> None:
        self.assert_refused("does not know four, it has one, three, two", "four")

    def test_a_name_that_could_be_an_option_changes_nothing(self) -> None:
        self.cluster.claims[0]["metadata"]["name"] = "--all"
        self.assert_refused("'--all' is no name")


if __name__ == "__main__":
    unittest.main()
