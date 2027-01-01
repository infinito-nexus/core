# covers: roles/svc-db-redis/tasks/02_kubernetes.yml roles/svc-db-redis/filter_plugins/redis_kubernetes.py utils/roles/db/redis_cluster.py
"""The deploy ends all instances only for their own passwords, and refuses in time."""

from __future__ import annotations

import copy
import json
import re
import unittest
from typing import Any

from ._deploy import Done, deploy, pod_on
from ._engine import server
from .test_redis_cluster import ROLE, _objects, _value

READ = (
    "REDIS_CLUSTER",
    "REDIS_CLUSTER_KINDS",
    "REDIS_CLUSTER_LABELS",
    "REDIS_CLUSTER_SETTINGS",
    "REDIS_VERSION",
)


class TestRedisDeploy(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.variables = {
            **{
                name: json.loads(_value(f"{{{{ {name} | to_json }}}}")) for name in READ
            },
            "engine_servers": [
                *(server(name, "9.99") for name in "abc"),
                {"kind": "StorageClass", "metadata": {"name": "local-path"}},
            ],
        }
        workload = _objects()["StatefulSet", "redis"]
        cls.workload = {**workload, "status": {"readyReplicas": 3}}

    def _deploy(self, *held: dict[str, Any], **changed: Any) -> Done:
        variables = {**self.variables, **changed}
        return deploy(ROLE, "02_kubernetes.yml", variables, [*held], {})

    def test_a_deploy_without_a_change_only_applies(self) -> None:
        for held in ((), (self.workload,)):
            with self.subTest(held=len(held)):
                done = self._deploy(*held)
                self.assertEqual((0, ["apply"]), (done.code, done.calls), done.said)

    def test_a_new_password_among_the_instances_ends_all_of_them_first(self) -> None:
        settings = copy.deepcopy(self.variables["REDIS_CLUSTER_SETTINGS"])
        for name in settings["internal"]:
            settings["internal"][name] = "another-word"
        marks = self.workload["spec"]["template"]["metadata"]["labels"]
        done = self._deploy(
            self.workload,
            pod_on("a", "redis-0", marks),
            REDIS_CLUSTER_SETTINGS=settings,
        )
        self.assertEqual(0, done.code, done.said)
        self.assertEqual(["scale statefulset/redis", "wait pods", "apply"], done.calls)

    def test_the_proxy_waits_with_the_instances_for_a_lost_server(self) -> None:
        held = [copy.deepcopy(self.workload), _objects()["DaemonSet", "proxy"]]
        held[0]["status"]["readyReplicas"] = 2
        marks = self.workload["spec"]["template"]["metadata"]["labels"]
        pods = [
            pod_on(place, f"redis-{number}", marks)
            for number, place in enumerate("abc")
        ]
        servers = copy.deepcopy(self.variables["engine_servers"])
        password = "REDIS_HAPROXY_CHECK_PASSWORD"
        settings = json.loads(
            _value("{{ REDIS_CLUSTER_SETTINGS | to_json }}", **{password: "new"})
        )
        for word, lost in (("all three run", False), ("one is lost", True)):
            for condition in servers[0]["status"]["conditions"]:
                condition["status"] = "Unknown" if lost else "True"
            with self.subTest(word):
                done = self._deploy(
                    *held,
                    *pods,
                    engine_servers=servers,
                    REDIS_CLUSTER_SETTINGS=settings,
                )
                self.assertEqual((0, ["apply"]), (done.code, done.calls), done.said)
                same = [
                    old["spec"] == new["spec"]
                    for old, new in zip(held, done.held, strict=True)
                ]
                self.assertEqual([lost, lost], same)

    def test_data_of_another_release_line_is_left_as_it_is(self) -> None:
        text = json.dumps(self.workload)
        older = json.loads(re.sub(r'("image": "redis:)\d+', r"\g<1>1", text))
        self.assertNotEqual(self.workload, older)
        done = self._deploy(older)
        self.assertNotEqual(0, done.code)
        self.assertIn("so nothing was changed", " ".join(done.said.split()))
        self.assertEqual([], done.calls)


if __name__ == "__main__":
    unittest.main()
