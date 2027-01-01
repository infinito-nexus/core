# covers: utils/roles/db/cloudnativepg/** utils/roles/db/cluster/**
from __future__ import annotations

import base64
import json
import unittest
from functools import partial
from typing import Any

from utils.kubernetes.cluster import NAMESPACE_LABEL
from utils.kubernetes.servers import lost_servers
from utils.kubernetes.status import (
    ENGINE_LABEL,
    HEALTHY,
    INSTANCE,
    INSTANCE_LABEL,
    NOWHERE,
    RESTARTED,
)
from utils.roles.db.cloudnativepg.apps import consumer_manifests
from utils.roles.db.cloudnativepg.checks import (
    image_steps,
    memory_gaps,
    version_gaps,
)
from utils.roles.db.cloudnativepg.engine import engine_manifests, held_back
from utils.roles.db.cluster import checks
from utils.roles.db.cluster.checks import cluster_gaps, lost_places, volume_gaps

release_gaps = partial(checks.release_gaps, product="PostgreSQL")
ROLE = "svc-db-x"
OPERATOR = "svc-db-operator"
SIZES = {"cpus": "1.5", "mem_limit": "1g", "mem_reservation": "512m"}
SETTINGS: dict[str, Any] = {
    **SIZES,
    "name": "main",
    "image": "engine:19.0",
    "instances": 3,
    "storage": "20GB",
    "storage_class": "local",
    "parameters": {"max_connections": 200},
    "node_loss_seconds": 60,
    "lease_retry_seconds": 1,
    "port": 5432,
    "status_port": 8000,
    "write_service": "entry",
    "consumers": ["web-app-a", "web-app-b"],
    "operator": OPERATOR,
    "operator_version": "1.0",
    "held": [],
    "pods": [],
    "lost": [],
    "closed_ranges": ["192.0.2.10"],
    "api_port": 6443,
    "dns_rule": {"ports": [{"port": 53, "protocol": "UDP"}]},
    "proxy": {
        **SIZES,
        "image": "proxy:1",
        "config": "listen",
        "ready_port": 8404,
        "drain_seconds": 5,
    },
    "guard": {
        **SIZES,
        "script": "look",
        "statement": "SELECT 1",
        "program": "kill",
        "connect_seconds": 5,
        "interval_seconds": 3,
    },
}
APP: dict[str, Any] = {
    "application": "web-app-a",
    "username": "app_a",
    "password": "first",
    "database": "app_a",
    "extensions": ["vector"],
}


def _all(manifests: dict[str, Any]) -> list[dict[str, Any]]:
    return [*manifests["base"], *(item for wave in manifests["waves"] for item in wave)]


def _found(manifests: dict[str, Any], kind: str, name: str | None = None) -> Any:
    (item,) = [
        item
        for item in _all(manifests)
        if item["kind"] == kind and name in (None, item["metadata"]["name"])
    ]
    return item


def _sources(rule: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for source in rule["from"]:
        for expression in (source.get("namespaceSelector") or {}).get(
            "matchExpressions", ()
        ):
            assert expression["key"] == NAMESPACE_LABEL
            found += expression["values"]
        found += (source.get("podSelector") or {}).get("matchLabels", {}).values()
    return found


def _led_to(service: dict[str, Any], server: str, ready: set[str]) -> set[str]:
    """
    Args:
        service: the spec of a Service.
        server: the server of the client.
        ready: the servers with a ready pod of the Service.

    Returns:
        The servers whose pods Kubernetes may choose for the client.
    """
    own = ready & {server}
    if service.get("internalTrafficPolicy") == "Local":
        return own
    if service.get("trafficDistribution") == "PreferSameNode":
        return own or ready
    return ready


class TestEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.manifests = engine_manifests(ROLE, SETTINGS)

    def _openings(self, name: str) -> list[tuple[list[str], list[int]]]:
        spec = _found(self.manifests, "NetworkPolicy", name)["spec"]
        return [
            (_sources(rule), [port["port"] for port in rule["ports"]])
            for rule in spec["ingress"]
        ]

    def test_the_instances_run_before_the_proxy_that_leads_to_them(self) -> None:
        kinds = [[item["kind"] for item in wave] for wave in self.manifests["waves"]]
        self.assertEqual([["Cluster"], ["DaemonSet"]], kinds)

    def test_an_app_reaches_the_proxy_on_the_port_of_the_engine_only(self) -> None:
        policy = _found(self.manifests, "NetworkPolicy", "consumers")["spec"]
        entry = _found(self.manifests, "Service", "entry")["spec"]
        self.assertEqual(
            [(["web-app-a", "web-app-b"], [5432])], self._openings("consumers")
        )
        self.assertEqual(entry["selector"], policy["podSelector"]["matchLabels"])

    def test_no_app_reaches_an_instance(self) -> None:
        self.assertEqual(
            [(["main", "proxy"], [5432, 8000]), ([OPERATOR], [8000])],
            self._openings("instances"),
        )

    def test_without_an_app_nobody_reaches_the_proxy(self) -> None:
        self.manifests = engine_manifests(ROLE, {**SETTINGS, "consumers": []})
        names = [
            item["metadata"]["name"]
            for item in _all(self.manifests)
            if item["kind"] == "NetworkPolicy"
        ]
        self.assertNotIn("consumers", names)

    def test_the_proxy_starts_anew_when_its_settings_change(self) -> None:
        other = {**SETTINGS, "proxy": {**SETTINGS["proxy"], "config": "other"}}
        volumes = [
            _found(found, "DaemonSet")["spec"]["template"]["spec"]["volumes"]
            for found in (self.manifests, engine_manifests(ROLE, other))
        ]
        self.assertNotEqual(*volumes)

    def test_an_app_without_a_proxy_on_its_server_is_led_to_another(self) -> None:
        entry = _found(self.manifests, "Service", "entry")["spec"]
        self.assertEqual({"s1"}, _led_to(entry, "s1", {"s1", "s2"}))
        self.assertEqual({"s2"}, _led_to(entry, "s1", {"s2"}))

    def test_a_proxy_that_ends_still_answers_who_is_led_to_it(self) -> None:
        pod = _found(self.manifests, "DaemonSet")["spec"]["template"]["spec"]
        goes_on = pod["containers"][0]["lifecycle"]["preStop"]["sleep"]["seconds"]
        self.assertGreater(goes_on, 0)
        self.assertLess(goes_on, pod.get("terminationGracePeriodSeconds", 30))

    def test_the_proxy_finds_an_instance_that_is_not_ready(self) -> None:
        found = _found(self.manifests, "Service", "main-instances")["spec"]
        self.assertTrue(found["publishNotReadyAddresses"])
        self.assertEqual("None", found["clusterIP"])

    def test_a_write_waits_for_a_replica(self) -> None:
        engine = _found(self.manifests, "Cluster")["spec"]["postgresql"]
        self.assertEqual("required", engine["synchronous"]["dataDurability"])
        self.assertTrue(engine["synchronous"]["failoverQuorum"])
        self.assertEqual("200", engine["parameters"]["max_connections"])


class TestGuard(unittest.TestCase):
    def _cluster(self, **guard: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        settings = {**SETTINGS, "guard": {**SETTINGS["guard"], **guard}}
        manifests = engine_manifests(ROLE, settings)
        pod: dict[str, Any] = {"spec": {"containers": [], "volumes": []}}
        notes = _found(manifests, "Cluster")["metadata"]["annotations"]
        for step in json.loads(notes["cnpg.io/podPatch"]):
            self.assertEqual("add", step["op"])
            _root, spec, field, end = step["path"].split("/")
            self.assertEqual("-", end)
            pod[spec][field].append(step["value"])
        return manifests, pod["spec"]

    def test_it_reads_its_files_and_reaches_the_socket_of_the_instance(self) -> None:
        manifests, pod = self._cluster()
        (container,), (volume,) = pod["containers"], pod["volumes"]
        files = _found(manifests, "ConfigMap", volume["configMap"]["name"])["data"]
        mounts = {item["name"]: item["mountPath"] for item in container["volumeMounts"]}
        given = {item["name"]: item["value"] for item in container["env"]}
        folder = mounts.pop(volume["name"])
        self.assertEqual({"scratch-data": "/controller"}, mounts)
        self.assertEqual("/controller/run", given["PGHOST"])
        self.assertEqual(
            {container["command"][-1], given["STATEMENT_FILE"], given["PROGRAM_FILE"]},
            {f"{folder}/{name}" for name in files},
        )

    def test_the_operator_rolls_a_change_of_it_out(self) -> None:
        notes = [
            _found(self._cluster(**change)[0], "Cluster")["metadata"]["annotations"]
            for change in ({}, {}, {"script": "other"}, {"connect_seconds": 9})
        ]
        marks = [note["kubectl.kubernetes.io/restartedAt"] for note in notes]
        self.assertEqual(marks[0], marks[1])
        self.assertEqual(3, len(set(marks)))


class TestConsumer(unittest.TestCase):
    def test_the_password_is_in_the_secret_only(self) -> None:
        found = consumer_manifests(ROLE, SETTINGS, APP)
        secret = _found(found, "Secret")
        self.assertEqual(b"first", base64.b64decode(secret["data"]["password"]))
        rest = [item for item in _all(found) if item is not secret]
        self.assertNotIn("first", json.dumps(rest))

    def test_a_new_password_gives_the_login_a_new_secret(self) -> None:
        names = []
        for password in ("first", "second"):
            app = {**APP, "password": password}
            found = consumer_manifests(ROLE, SETTINGS, app)
            name = _found(found, "Secret")["metadata"]["name"]
            login = _found(found, "DatabaseRole")["spec"]
            self.assertEqual({"name": name}, login["passwordSecret"])
            names.append(name)
        self.assertNotEqual(*names)

    def test_every_object_belongs_to_the_part_of_the_app(self) -> None:
        for item in _all(consumer_manifests(ROLE, SETTINGS, APP)):
            with self.subTest(item["kind"]):
                self.assertEqual(
                    "web-app-a", item["metadata"]["labels"]["infinito.nexus/part"]
                )

    def test_data_stays_when_the_objects_go_and_strangers_stay_out(self) -> None:
        found = consumer_manifests(ROLE, SETTINGS, APP)
        database = _found(found, "Database")["spec"]
        login = _found(found, "DatabaseRole")["spec"]
        self.assertEqual("retain", database["databaseReclaimPolicy"])
        self.assertEqual("retain", login["databaseRoleReclaimPolicy"])
        self.assertEqual(
            [{"name": "public", "type": "revoke"}], database["permissions"]["connect"]
        )

    def test_an_app_without_extensions_has_no_list_of_them(self) -> None:
        with_one = consumer_manifests(ROLE, SETTINGS, APP)
        without = consumer_manifests(ROLE, SETTINGS, {**APP, "extensions": []})
        self.assertEqual(
            [{"name": "vector"}], _found(with_one, "Database")["spec"]["extensions"]
        )
        self.assertNotIn("extensions", _found(without, "Database")["spec"])

    def test_a_name_kubernetes_refuses_stays_in_the_engine(self) -> None:
        login = _found(consumer_manifests(ROLE, SETTINGS, APP), "DatabaseRole")
        self.assertEqual("app-a", login["metadata"]["name"])
        self.assertEqual("app_a", login["spec"]["name"])


LOCAL = {"kind": "StorageClass", "metadata": {"name": "local"}}


def _server(name: str, *, is_lost: bool = False, **spec: Any) -> dict[str, Any]:
    ready = "Unknown" if is_lost else "True"
    return {
        "kind": "Node",
        "metadata": {"name": name},
        "spec": spec,
        "status": {
            "conditions": [{"type": "Ready", "status": ready}],
            "nodeInfo": {"kubeletVersion": "v1.37.4+k3s1"},
        },
    }


def _held(**notes: str) -> dict[str, Any]:
    return {
        "metadata": {"name": "main", "annotations": notes},
        "spec": {
            "instances": 3,
            "storage": {"size": "20Gi", "storageClass": "local"},
        },
    }


def _stored(**storage: str) -> dict[str, Any]:
    held = _held()
    held["spec"]["storage"].update(storage)
    return held


class TestClusterGaps(unittest.TestCase):
    def _gaps(self, *items: dict[str, Any], held: tuple = ()) -> list[str]:
        return cluster_gaps(items, 3, "local", held)

    def test_a_lost_server_stops_the_first_deploy_only(self) -> None:
        servers = (_server("a"), _server("b"), _server("c", is_lost=True))
        self.assertEqual(1, len(self._gaps(*servers, LOCAL)))
        self.assertEqual([], self._gaps(*servers, LOCAL, held=(_held(),)))
        self.assertEqual(["c"], lost_servers([*servers, LOCAL]))

    def test_a_closed_server_keeps_the_instance_it_has(self) -> None:
        closed = {"key": "maintenance", "effect": "NoSchedule"}
        servers = [_server(name, taints=[closed]) for name in "abc"]
        self.assertEqual([], self._gaps(*servers, LOCAL, held=(_held(),)))
        self.assertEqual([], lost_servers(servers))

    def test_too_few_servers_leave_one_instance_without_a_place(self) -> None:
        for is_lost, lost in ((False, []), (True, ["b"])):
            servers = [_server("a"), _server("b", is_lost=is_lost), LOCAL]
            with self.subTest(is_lost=is_lost):
                self.assertEqual([NOWHERE, *lost], lost_places(servers, 3))
                more = [_server(name) for name in "cd"]
                self.assertEqual(lost, lost_places([*servers, *more], 3))
        servers = [_server("a"), _server("b"), _server("c", is_lost=True)]
        self.assertEqual([NOWHERE, "c"], lost_places(servers, 3))

    def test_two_lost_servers_leave_nobody_to_confirm_a_write(self) -> None:
        servers = [_server("a"), *(_server(name, is_lost=True) for name in "bc")]
        (gap,) = self._gaps(*servers, LOCAL, held=(_held(),))
        self.assertRegex(gap, "2 servers .* has 1: a$")

    def test_three_servers_of_a_supported_version_pass(self) -> None:
        servers = [*map(_server, "abc"), LOCAL]
        self.assertEqual([], self._gaps(*servers))
        self.assertEqual([], version_gaps(servers, ["1.36", "1.37"]))

    def test_a_server_that_takes_no_pod_does_not_count(self) -> None:
        closed = {"key": "maintenance", "effect": "NoSchedule"}
        for third in (_server("c", is_lost=True), _server("c", taints=[closed])):
            with self.subTest(third):
                (gap,) = self._gaps(_server("a"), _server("b"), third, LOCAL)
                self.assertRegex(gap, "3 servers .* has 2: a, b$")

    def test_a_server_that_prefers_other_pods_counts(self) -> None:
        soft = {"key": "busy", "effect": "PreferNoSchedule"}
        third = _server("c", taints=[soft])
        self.assertEqual([], self._gaps(_server("a"), _server("b"), third, LOCAL))

    def test_a_version_the_operator_does_not_know_is_named(self) -> None:
        for version in ("v1.35.9+k3s1", "v1.38.0+k3s1"):
            with self.subTest(version):
                third = _server("c")
                third["status"]["nodeInfo"]["kubeletVersion"] = version
                servers = [_server("a"), _server("b"), third, LOCAL]
                (gap,) = version_gaps(servers, ["1.36", "1.37"])
                self.assertIn(version, gap)

    def test_a_missing_storage_class_is_named(self) -> None:
        (gap,) = self._gaps(*map(_server, "abc"))
        self.assertIn("storage class local", gap)


class TestVolumeGaps(unittest.TestCase):
    def _gaps(self, storage: str, *held: dict[str, Any]) -> list[str]:
        growing = {
            "kind": "StorageClass",
            "metadata": {"name": "growing"},
            "allowVolumeExpansion": True,
        }
        storage_class = held[0]["spec"]["storage"]["storageClass"] if held else "local"
        return volume_gaps([LOCAL, growing], storage, storage_class, held)

    def test_a_class_that_cannot_grow_is_named_before_the_first_change(self) -> None:
        (gap,) = self._gaps("40GiB", _held())
        self.assertRegex(gap, "main .* class local")
        self.assertEqual([], self._gaps("40GiB", _stored(storageClass="growing")))

    def test_the_same_size_in_other_words_is_no_change(self) -> None:
        self.assertEqual([], self._gaps("20GiB", _held()))
        self.assertEqual([], self._gaps("20GB", _stored(size="20000000000")))

    def test_no_volume_becomes_smaller(self) -> None:
        for storage_class in ("local", "growing"):
            with self.subTest(storage_class):
                held = _stored(storageClass=storage_class)
                self.assertEqual(1, len(self._gaps("10GiB", held)))

    def test_a_volume_keeps_its_class(self) -> None:
        self.assertEqual(1, len(volume_gaps([LOCAL], "20GiB", "other", [_held()])))

    def test_a_new_cluster_takes_any_size(self) -> None:
        self.assertEqual([], self._gaps("1TiB"))


class TestMemoryGaps(unittest.TestCase):
    def _gaps(self, reserved: str, shared: str) -> list[str]:
        return memory_gaps(
            {
                "mem_reservation": reserved,
                "mem_limit": "16g",
                "parameters": {"shared_buffers": shared},
            }
        )

    def test_a_limit_that_outgrows_the_reservation_is_named(self) -> None:
        (gap,) = self._gaps("3g", "4096MB")
        self.assertRegex(gap, r"mem_limit 16g .*\.mem_reservation 3g")

    def test_both_sizes_count_in_the_units_of_postgresql(self) -> None:
        self.assertEqual([], self._gaps("4g", "4096MB"))
        self.assertEqual(1, len(self._gaps("4g", "4097MB")))


class TestRestart(unittest.TestCase):
    def _notes(self, *held: dict[str, Any], **changes: Any) -> dict[str, str]:
        manifests = engine_manifests(ROLE, {**SETTINGS, "held": held, **changes})
        return _found(manifests, "Cluster")["metadata"]["annotations"]

    def _running(self, restarted: str) -> dict[str, Any]:
        return _held(**{**self._notes(), RESTARTED: restarted})

    def test_a_restart_by_hand_stays(self) -> None:
        by_hand = "2026-12-28T10:00:00Z"
        self.assertEqual(by_hand, self._notes(self._running(by_hand))[RESTARTED])

    def test_the_deploy_can_wait_for_new_settings(self) -> None:
        running = self._running("2026-12-28T10:00:00Z")
        changes = (
            {"mem_limit": "2g"},
            {"parameters": {"max_connections": 300}},
            {"image": "engine:19.1"},
            {"operator_version": "1.1"},
        )
        marks = {self._notes(running, **change)[RESTARTED] for change in changes}
        self.assertEqual(len(changes), len(marks))
        self.assertTrue(marks.isdisjoint(running["metadata"]["annotations"].values()))

    def test_a_larger_volume_restarts_nobody(self) -> None:
        running = self._running("before")
        self.assertEqual("before", self._notes(running, storage="40GB")[RESTARTED])


class TestLostServer(unittest.TestCase):
    def setUp(self) -> None:
        self.running = _found(engine_manifests(ROLE, SETTINGS), "Cluster")
        self.asked = {
            **SETTINGS,
            "image": "engine:19.1",
            "parameters": {"max_connections": 300},
        }
        labels = {ENGINE_LABEL: "main", INSTANCE_LABEL: INSTANCE}
        self.pods = [
            {
                "metadata": {"name": f"main-{server}", "labels": labels},
                "spec": {"nodeName": server},
            }
            for server in "abc"
        ]

    def _deployed(self, ready: int, *lost: str) -> dict[str, Any]:
        """
        Args:
            ready: how many instances run.
            lost: the servers that do not answer.
        """
        self.given = {
            **self.asked,
            "held": [{**self.running, "status": {"readyInstances": ready}}],
            "pods": self.pods,
            "lost": lost,
        }
        return _found(engine_manifests(ROLE, self.given), "Cluster")

    def test_a_new_image_with_new_settings_stops_no_deploy(self) -> None:
        pending = {**self.pods[2], "spec": {}}
        for why, last, place in (
            ("its pod stays", self.pods[2:], "c"),
            ("its pod found no other server", [pending], NOWHERE),
            ("its pod is gone", [], "c"),
        ):
            with self.subTest(why):
                self.pods = [*self.pods[:2], *last]
                self.assertEqual(self.running, self._deployed(2, place))
                self.assertEqual(1, len(held_back(ROLE, self.given)))

    def test_nothing_waits_when_nothing_changes(self) -> None:
        self.asked = SETTINGS
        self.assertEqual(self.running, self._deployed(2, "c"))
        self.assertEqual([], held_back(ROLE, self.given))

    def test_a_larger_volume_or_another_instance_does_not_wait_in_silence(self) -> None:
        for change in ({"storage": "40GB"}, {"instances": 5}):
            with self.subTest(change):
                self.asked = {**SETTINGS, **change}
                self.assertEqual(self.running, self._deployed(2, "c"))
                self.assertEqual(1, len(held_back(ROLE, self.given)))

    def test_the_settings_wait_for_a_lost_instance_only(self) -> None:
        for why, ready, lost in (
            ("an instance beside the lost one does not start", 1, ("c",)),
            ("no server is lost", 2, ()),
            ("the lost server has no instance", 3, ("d",)),
            ("another one has a wrong image", 2, ("d",)),
        ):
            with self.subTest(why):
                spec = self._deployed(ready, *lost)["spec"]
                self.assertEqual(self.asked["image"], spec["imageName"])
                self.assertEqual([], held_back(ROLE, self.given))

    def test_a_cluster_of_another_name_holds_nothing_back(self) -> None:
        self.running["metadata"]["name"] = "older"
        spec = self._deployed(2, "c")["spec"]
        self.assertEqual(self.asked["image"], spec["imageName"])


class TestReleaseGaps(unittest.TestCase):
    def test_the_same_release_line_passes(self) -> None:
        self.assertEqual([], release_gaps("19", "19.0-3.7.0", ["engine:19.2-1"]))
        self.assertEqual([], release_gaps("19", "19.0-3.7.0", []))

    def test_an_image_with_a_digest_belongs_to_the_line_of_its_tag(self) -> None:
        held = "registry:5000/engine:19.2-1@sha256:bc9b1beb"
        self.assertEqual([], release_gaps("19", "19.2-1@sha256:bc9b1beb", [held]))
        self.assertEqual(1, len(release_gaps("20", "20.0-1", [held])))

    def test_another_line_than_the_role_or_the_data_is_named(self) -> None:
        self.assertEqual(1, len(release_gaps("19", "18.1-3.6", [])))
        self.assertEqual(1, len(release_gaps("19", "19.0-3.7", ["engine:18.1-3.6"])))


def _running(name: str, image: str, phase: str) -> dict[str, Any]:
    return {
        "metadata": {"name": name},
        "spec": {"imageName": image},
        "status": {"phase": phase},
    }


class TestImageSteps(unittest.TestCase):
    def _steps(self, phase: str) -> list[str]:
        return image_steps([_running("main", "engine:1", phase)], "main", "engine:2")

    def test_a_healthy_cluster_takes_the_settings_before_the_image(self) -> None:
        self.assertEqual(["engine:1", "engine:2"], self._steps(HEALTHY))

    def test_an_image_that_never_starts_can_be_replaced(self) -> None:
        self.assertEqual(["engine:2"], self._steps("Waiting for the instances"))

    def test_the_same_image_and_a_new_cluster_take_one_step(self) -> None:
        for held in ([], [_running("main", "engine:1", HEALTHY)]):
            with self.subTest(len(held)):
                self.assertEqual(["engine:1"], image_steps(held, "main", "engine:1"))

    def test_the_image_of_another_cluster_is_no_step(self) -> None:
        held = [
            _running("trial", "other:7", HEALTHY),
            _running("main", "engine:1", HEALTHY),
        ]
        self.assertEqual(
            ["engine:1", "engine:2"], image_steps(held, "main", "engine:2")
        )


if __name__ == "__main__":
    unittest.main()
