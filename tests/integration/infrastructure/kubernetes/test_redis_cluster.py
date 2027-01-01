# covers: roles/svc-db-redis/** roles/sys-svc-compose/templates/kubernetes/** roles/sys-svc-compose/meta/services.yml plugins/lookup/network_consumers.py utils/roles/db/redis_cluster.py utils/roles/db/cluster/**
"""What the deploy hands to the cluster for the central Redis."""

from __future__ import annotations

import base64
import copy
import re
import unittest
from functools import partial
from typing import Any

from utils.kubernetes.engines import ENGINES, REPLICATED

from ._engine import rendered, tasks, value
from ._render import _trusted

ROLE = "svc-db-redis"
MANIFESTS = (
    "{{ application_id | redis_engine_manifests("
    "REDIS_CLUSTER_SETTINGS | combine({'held': held, 'lost': lost})) }}"
)
WAITING = (
    "{{ application_id | redis_held_back("
    "REDIS_CLUSTER_SETTINGS | combine({'held': held, 'lost': lost})) }}"
)
ANEW = (
    "{{ application_id | redis_starts_anew("
    "REDIS_CLUSTER_SETTINGS | combine({'held': held, 'lost': lost})) }}"
)


_value = partial(value, ROLE, held=[], lost=[])
_objects = partial(rendered, ROLE, MANIFESTS, held=[], lost=[])


def _files(objects: dict[tuple[str, str], dict[str, Any]], kind: str) -> dict[str, str]:
    found = {}
    for (own, _name), item in objects.items():
        if own == kind:
            found.update(item["data"])
    if kind == "Secret":
        return {key: base64.b64decode(text).decode() for key, text in found.items()}
    return found


class TestRedisCluster(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.objects = _objects()
        cls.workload = cls.objects["StatefulSet", "redis"]
        cls.pod = cls.workload["spec"]["template"]["spec"]

    def _running(self, ready: int = 3) -> list[dict[str, Any]]:
        """
        Args:
            ready: how many instances answer.

        Returns:
            The StatefulSet and its pods as the cluster lists them, each pod on
            the server of its number.
        """
        workload = {**copy.deepcopy(self.workload), "status": {"readyReplicas": ready}}
        marks = self.workload["spec"]["template"]["metadata"]["labels"]
        pods = [
            {
                "kind": "Pod",
                "metadata": {"name": f"redis-{number}", "labels": marks},
                "spec": {"nodeName": f"s{number}"},
            }
            for number in range(3)
        ]
        return [workload, *pods]

    def test_every_instance_is_reached_under_an_address_that_stays(self) -> None:
        config = _files(self.objects, "Secret")["haproxy.cfg"]
        hosts = re.findall(r"^ +server \S+ ([^.\s]+)\.\S+:(\d+) ", config, re.MULTILINE)
        self.assertEqual(self.workload["spec"]["replicas"], len(hosts))
        links = next(
            item["value"]
            for item in self.pod["containers"][0]["env"]
            if item["name"] == "INSTANCES"
        )
        for number, (host, port) in enumerate(hosts):
            with self.subTest(host):
                spec = self.objects["Service", host]["spec"]
                self.assertNotIn("clusterIP", spec)
                self.assertTrue(spec["publishNotReadyAddresses"])
                self.assertIn(int(port), [item["port"] for item in spec["ports"]])
                word = links.split()[number]
                self.assertEqual(
                    f"$({host.upper().replace('-', '_')}_SERVICE_HOST)", word
                )

    def test_a_lost_server_is_removed_with_its_instance(self) -> None:
        spec, engine = self.workload["spec"], REPLICATED["redis"]
        (claim,) = spec["volumeClaimTemplates"]
        marks = spec["template"]["metadata"]["labels"]
        self.assertEqual("redis", engine.cluster_of(claim["metadata"]["labels"]))
        self.assertEqual("redis", marks[engine.label])
        self.assertIn(engine.container, [one["name"] for one in self.pod["containers"]])
        self.assertTrue(any("readinessProbe" in one for one in self.pod["containers"]))
        self.assertNotIn("redis", ENGINES)

    def test_no_password_stands_in_a_pod_or_in_a_file_everybody_may_read(self) -> None:
        secrets = _files(self.objects, "Secret")
        words = re.findall(r">(\S+)", secrets["redis.conf"])
        self.assertEqual(4, len(words))
        shown = str(
            [item for (kind, _name), item in self.objects.items() if kind != "Secret"]
        )
        for word in {*words, secrets["sentinel_password"]}:
            self.assertNotIn(word, shown)

    def test_the_pods_have_no_right_the_level_restricted_refuses(self) -> None:
        for (kind, name), item in self.objects.items():
            if kind not in ("StatefulSet", "DaemonSet"):
                continue
            pod = item["spec"]["template"]["spec"]
            with self.subTest(name):
                self.assertTrue(pod["securityContext"]["runAsNonRoot"])
                self.assertFalse(pod["automountServiceAccountToken"])
                for container in pod["containers"]:
                    own = container["securityContext"]
                    self.assertTrue(own["readOnlyRootFilesystem"])
                    self.assertFalse(own["allowPrivilegeEscalation"])
                    self.assertEqual(["ALL"], own["capabilities"]["drop"])

    def test_only_the_apps_with_a_redis_get_in(self) -> None:
        (rule,) = self.objects["NetworkPolicy", "consumers"]["spec"]["ingress"]
        (source,) = rule["from"]
        (names,) = source["namespaceSelector"]["matchExpressions"]
        self.assertIn("web-app-gitlab", names["values"])
        self.assertNotIn("web-app-fider", names["values"])
        self.assertEqual([6379], [item["port"] for item in rule["ports"]])

    def test_a_second_deploy_hands_over_the_same(self) -> None:
        self.assertEqual(self.objects, _objects(held=self._running()))

    def test_a_deploy_goes_on_with_what_runs_while_a_server_is_lost(self) -> None:
        given = {
            "held": self._running(ready=2),
            "lost": ["s2"],
            "REDIS_SENTINEL_QUORUM": 3,
        }
        self.assertEqual(1, len(_value(WAITING, **given)))
        self.assertEqual(
            self.workload["spec"], _objects(**given)["StatefulSet", "redis"]["spec"]
        )
        self.assertEqual([], _value(WAITING, **{**given, "lost": []}))
        self.assertNotEqual(
            self.workload["spec"],
            _objects(**{**given, "lost": []})["StatefulSet", "redis"]["spec"],
        )

    def test_the_instances_end_together_once_their_own_password_changes(self) -> None:
        held = self._running()
        self.assertFalse(_value(ANEW))
        self.assertFalse(_value(ANEW, held=held))
        self.assertFalse(_value(ANEW, held=held, REDIS_PASSWORD="new"))
        for name in ("REDIS_SENTINEL_PASSWORD", "REDIS_REPLICA_PASSWORD"):
            with self.subTest(name):
                self.assertTrue(_value(ANEW, held=held, **{name: "new"}))
                self.assertFalse(
                    _value(
                        ANEW,
                        held=self._running(ready=2),
                        lost=["s2"],
                        **{name: "new"},
                    )
                )

    def test_a_new_password_of_the_apps_starts_the_pods_anew(self) -> None:
        later = _objects(REDIS_PASSWORD="new")["StatefulSet", "redis"]
        self.assertNotEqual(self.workload["spec"], later["spec"])

    def test_what_the_cluster_lacks_is_named_before_the_first_change(self) -> None:
        (given,) = [
            _trusted(task["vars"])
            for task in tasks(ROLE, "02_kubernetes.yml")
            if "redis_cluster_lacks" in task.get("vars", {})
        ]
        ready = [{"type": "Ready", "status": "True"}]
        servers = [
            {
                "kind": "Node",
                "metadata": {"name": name},
                "spec": {},
                "status": {"conditions": ready},
            }
            for name in "abc"
        ]
        local = {"kind": "StorageClass", "metadata": {"name": "local-path"}}
        older = self._running()
        older[0]["spec"]["template"]["spec"]["containers"][0]["image"] = "redis:7.4.1"
        larger = {**_value("{{ REDIS_CLUSTER }}"), "storage": "3GB"}
        renamed = {**_value("{{ REDIS_CLUSTER }}"), "name": "other"}
        for name, lacks, more in (
            ("all is there", 0, {}),
            ("all runs", 0, {"redis_held": self._running()}),
            ("two servers", 1, {"engine_servers": [*servers[:2], local]}),
            ("no storage class", 1, {"engine_servers": servers}),
            ("data of an older release", 1, {"redis_held": older}),
            (
                "another size",
                1,
                {"redis_held": self._running(), "REDIS_CLUSTER": larger},
            ),
            (
                "another name",
                1,
                {"redis_held": self._running(), "REDIS_CLUSTER": renamed},
            ),
        ):
            with self.subTest(name):
                known = {"engine_servers": [*servers, local], "redis_held": [], **more}
                found = _value(given["redis_cluster_lacks"], **{**given, **known})
                self.assertEqual(lacks, len(found), found)


if __name__ == "__main__":
    unittest.main()
