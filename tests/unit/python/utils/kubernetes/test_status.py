# covers: utils/kubernetes/cluster.py utils/kubernetes/status.py
from __future__ import annotations

import unittest
from typing import Any, ClassVar

from utils.kubernetes.cluster import ClusterError
from utils.kubernetes.status import (
    HEALTHY,
    INCOMPLETE,
    NOWHERE,
    RESTARTED,
    current,
    explained,
    is_renewed,
    is_running,
    pod_labels,
    troubles,
)


def _deployed(generation: int, replicas: int) -> dict[str, Any]:
    return {
        "kind": "Deployment",
        "metadata": {"name": "app", "generation": generation},
        "spec": {"replicas": 1},
        "status": {
            "observedGeneration": 2,
            "replicas": replicas,
            "updatedReplicas": 1,
            "availableReplicas": 1,
        },
    }


def _pod(service: str, revision: str, minute: int) -> dict[str, Any]:
    return {
        "metadata": {
            "name": f"{service}-1",
            "labels": {"service": service, "pod-template-hash": revision},
            "creationTimestamp": f"2026-12-23T20:{minute:02}:00Z",
        }
    }


def _cluster(seen: int, ready: int, phase: str) -> dict[str, Any]:
    condition = {"type": "Ready", "status": "True", "observedGeneration": seen}
    return {
        "kind": "Cluster",
        "metadata": {"name": "main", "generation": 2},
        "spec": {"instances": 3},
        "status": {"conditions": [condition], "readyInstances": ready, "phase": phase},
    }


def _instance(restarted: str) -> dict[str, Any]:
    marks = {"cnpg.io/cluster": "main", "cnpg.io/podRole": "instance"}
    return {"metadata": {"labels": marks, "annotations": {RESTARTED: restarted}}}


def _login(applied: bool | None, seen: int, message: str = "") -> dict[str, Any]:
    return {
        "kind": "DatabaseRole",
        "metadata": {"name": "app", "generation": 2},
        "status": {"applied": applied, "observedGeneration": seen, "message": message},
    }


class TestAddOnKinds(unittest.TestCase):
    def test_a_cluster_runs_once_every_instance_has_the_newest_settings(self) -> None:
        self.assertTrue(is_running(_cluster(seen=2, ready=3, phase=HEALTHY)))
        self.assertFalse(is_running(_cluster(seen=1, ready=3, phase=HEALTHY)))
        self.assertFalse(is_running(_cluster(seen=2, ready=2, phase=HEALTHY)))
        self.assertFalse(is_running(_cluster(seen=2, ready=3, phase="Upgrading")))

    def test_a_cluster_the_operator_has_not_seen_does_not_run(self) -> None:
        fresh = _cluster(seen=2, ready=3, phase=HEALTHY)
        del fresh["status"]
        self.assertFalse(is_running(fresh))

    def test_a_login_counts_once_the_engine_took_the_newest_settings(self) -> None:
        self.assertTrue(is_running(_login(applied=True, seen=2)))
        self.assertFalse(is_running(_login(applied=True, seen=1)))
        self.assertFalse(is_running(_login(applied=None, seen=2)))

    def test_only_a_refusal_of_the_newest_settings_is_final(self) -> None:
        items = [
            _login(applied=False, seen=2, message="no such secret"),
            _login(applied=False, seen=1, message="old"),
            _cluster(seen=2, ready=1, phase="Creating a replica"),
        ]
        self.assertEqual(
            [
                ("DatabaseRole/app: no such secret", True),
                ("DatabaseRole/app: old", False),
                ("Cluster/main: Creating a replica", False),
            ],
            explained(items),
        )

    def test_the_pods_of_a_cluster_carry_the_label_of_its_operator(self) -> None:
        self.assertEqual(
            {"cnpg.io/cluster": "main"}, pod_labels(_cluster(2, 3, HEALTHY))
        )

    def test_a_restart_counts_once_every_instance_made_it(self) -> None:
        item = _cluster(seen=2, ready=3, phase=HEALTHY)
        self.assertTrue(is_renewed(item, [_instance("old")]))
        item["metadata"]["annotations"] = {RESTARTED: "new"}
        self.assertFalse(is_renewed(item, [_instance("new"), _instance("old")]))
        self.assertTrue(is_renewed(item, [_instance("new"), _instance("new")]))

    def test_only_the_instances_make_the_restart_of_a_cluster(self) -> None:
        item = _cluster(seen=2, ready=3, phase=HEALTHY)
        item["metadata"]["annotations"] = {RESTARTED: "new"}
        joining = _instance("old")
        joining["metadata"]["labels"] = {"cnpg.io/cluster": "main"}
        bare = {"metadata": {"name": "stranger"}}
        self.assertTrue(is_renewed(item, [_instance("new"), joining, bare]))

    def _after_a_loss(self, phase: str, **status: Any) -> dict[str, Any]:
        item = _cluster(seen=2, ready=2, phase=phase)
        item["status"]["conditions"][0]["status"] = "False"
        item["status"].update({"currentPrimary": "main-1", **status})
        return item

    def _placed(self, *servers: str) -> list[dict[str, Any]]:
        pods = []
        for number, server in enumerate(servers, start=1):
            pod = _instance("new")
            pod["metadata"]["name"] = f"main-{number}"
            pods.append({**pod, "spec": {"nodeName": server}})
        return pods

    def test_the_instance_on_a_lost_server_holds_nobody_up(self) -> None:
        pods = self._placed("s1", "s2", "s3")
        for phase in (HEALTHY, INCOMPLETE):
            with self.subTest(phase):
                self.assertTrue(is_running(self._after_a_loss(phase), pods, ["s3"]))
        self.assertFalse(is_running(self._after_a_loss(INCOMPLETE), pods, []))
        self.assertFalse(is_running(self._after_a_loss(INCOMPLETE), pods, ["s4"]))

    def test_an_instance_without_a_server_waits_for_a_new_one_only(self) -> None:
        pods = self._placed("s1", "s2", "s3")
        del pods[2]["spec"]["nodeName"]
        self.assertTrue(is_running(self._after_a_loss(INCOMPLETE), pods, [NOWHERE]))
        self.assertFalse(is_running(self._after_a_loss(INCOMPLETE), pods, []))
        self.assertFalse(is_running(self._after_a_loss(INCOMPLETE), pods, ["s4"]))

    def test_a_lost_writer_has_to_be_replaced_first(self) -> None:
        pods = self._placed("s1", "s2", "s3")
        for writer, runs in (("main-1", True), ("main-3", False)):
            with self.subTest(writer):
                item = self._after_a_loss(HEALTHY, currentPrimary=writer)
                self.assertIs(runs, is_running(item, pods, ["s3"]))

    def test_one_instance_alone_confirms_no_write(self) -> None:
        item = self._after_a_loss(INCOMPLETE, readyInstances=1)
        self.assertFalse(is_running(item, self._placed("s1", "s2", "s3"), ["s2", "s3"]))

    def test_an_instance_on_a_lost_server_makes_its_restart_later(self) -> None:
        item, pods = self._after_a_loss(INCOMPLETE), self._placed("s1", "s2", "s3")
        item["metadata"]["annotations"] = {RESTARTED: "new"}
        pods[2]["metadata"]["annotations"] = {RESTARTED: "old"}
        self.assertTrue(is_renewed(item, pods, ["s3"]))
        self.assertFalse(is_renewed(item, pods, ["s2"]))

    def test_a_kind_is_ready_once_the_cluster_knows_it(self) -> None:
        kind: dict[str, Any] = {
            "kind": "CustomResourceDefinition",
            "metadata": {"name": "clusters.postgresql.cnpg.io"},
        }
        self.assertFalse(is_running(kind))
        kind["status"] = {"conditions": [{"type": "Established", "status": "True"}]}
        self.assertTrue(is_running(kind))


class TestIsRunning(unittest.TestCase):
    def test_a_parked_job_holds_nobody_up(self) -> None:
        job = {
            "kind": "Job",
            "metadata": {"name": "install-1"},
            "spec": {"suspend": True},
            "status": {},
        }
        self.assertTrue(is_running(job))
        job["spec"]["suspend"] = False
        self.assertFalse(is_running(job))

    def test_a_job_without_attempts_left_is_named_with_its_reason(self) -> None:
        failed = {"type": "Failed", "status": "True", "message": "too often"}
        job = {
            "kind": "Job",
            "metadata": {"name": "install-1"},
            "spec": {},
            "status": {"conditions": [failed]},
        }
        with self.assertRaisesRegex(ClusterError, "Job/install-1 failed: too often"):
            is_running(job)

    def test_a_replica_of_the_old_template_does_not_count(self) -> None:
        self.assertFalse(is_running(_deployed(generation=2, replicas=2)))
        self.assertTrue(is_running(_deployed(generation=2, replicas=1)))

    def test_a_status_from_before_the_change_does_not_count(self) -> None:
        self.assertFalse(is_running(_deployed(generation=3, replicas=1)))

    def test_one_copy_per_server_counts_every_server(self) -> None:
        item = {
            "kind": "DaemonSet",
            "metadata": {"name": "edge", "generation": 1},
            "status": {
                "observedGeneration": 1,
                "desiredNumberScheduled": 3,
                "updatedNumberScheduled": 3,
                "numberAvailable": 2,
            },
        }
        self.assertFalse(is_running(item))
        item["status"]["numberAvailable"] = 3
        self.assertTrue(is_running(item))

    def test_a_copy_per_server_on_no_server_does_not_run(self) -> None:
        item = {
            "kind": "DaemonSet",
            "metadata": {"name": "edge", "generation": 1},
            "status": {"observedGeneration": 1, "desiredNumberScheduled": 0},
        }
        self.assertFalse(is_running(item))


class TestCurrent(unittest.TestCase):
    def test_a_pod_the_update_has_yet_to_replace_does_not_count(self) -> None:
        old, new, other = _pod("app", "a", 1), _pod("app", "b", 2), _pod("db", "c", 3)
        mark = {"service": "app"}.items()
        for pods, counted in (
            ([new, other, old], [new]),
            ([old, other], [old]),
            ([other], []),
        ):
            with self.subTest(pods=len(pods)):
                self.assertEqual(counted, current(pods, mark))

    def test_a_pod_without_labels_belongs_to_nobody(self) -> None:
        own, bare = _pod("app", "a", 1), {"metadata": {"name": "stranger"}}
        self.assertEqual([own], current([bare, own], {"service": "app"}.items()))


class TestTroubles(unittest.TestCase):
    def test_a_pod_without_a_server_names_what_is_missing(self) -> None:
        condition = {
            "type": "PodScheduled",
            "status": "False",
            "message": "0/4 nodes are available: 4 Insufficient memory.",
        }
        pod = {"metadata": {"name": "x-1"}, "status": {"conditions": [condition]}}
        self.assertEqual(
            [("x-1: 0/4 nodes are available: 4 Insufficient memory.", False)],
            troubles([pod]),
        )

    def test_a_failing_step_before_the_app_is_named(self) -> None:
        def waits(reason: str, **more: dict) -> list[dict]:
            return [{"state": {"waiting": {"reason": reason}}, **more}]

        ended = {"terminated": {"exitCode": 1, "message": "cp: no space left\n"}}
        status = {
            "initContainerStatuses": waits("CrashLoopBackOff", lastState=ended),
            "containerStatuses": waits("PodInitializing"),
        }
        found = troubles([{"metadata": {"name": "x-1"}, "status": status}])
        self.assertEqual([True, False], [stuck for _, stuck in found])
        self.assertRegex(found[0][0], "CrashLoopBackOff.*1.*cp: no space left$")


class TestStatefulSet(unittest.TestCase):
    MARKS: ClassVar[dict[str, str]] = {"app": "engine"}

    def _item(self) -> dict[str, Any]:
        return {
            "kind": "StatefulSet",
            "metadata": {"name": "engine", "generation": 2},
            "spec": {
                "replicas": 3,
                "template": {"metadata": {"labels": self.MARKS}},
            },
            "status": {
                "observedGeneration": 2,
                "updateRevision": "new",
                "replicas": 3,
                "updatedReplicas": 3,
                "availableReplicas": 2,
            },
        }

    def _pod(self, server: str, ready: str = "True", revision: str = "new") -> Any:
        marks = {**self.MARKS, "controller-revision-hash": revision}
        return {
            "metadata": {"name": f"on-{server}", "labels": marks},
            "spec": {"nodeName": server} if server else {},
            "status": {"conditions": [{"type": "Ready", "status": ready}]},
        }

    def test_the_replica_on_a_lost_server_holds_nobody_up(self) -> None:
        pods = [self._pod("s1"), self._pod("s2"), self._pod("s3", ready="Unknown")]
        self.assertTrue(is_running(self._item(), pods, ["s3"]))
        self.assertFalse(is_running(self._item(), pods, []))
        self.assertFalse(is_running(self._item(), pods, ["s2"]))

    def test_the_replica_whose_volume_is_on_a_lost_server_waits_for_it(self) -> None:
        pods = [self._pod("s1"), self._pod("s2"), self._pod("", ready="False")]
        self.assertTrue(is_running(self._item(), pods, ["s3"]))
        self.assertFalse(is_running(self._item(), pods, []))

    def test_every_other_replica_is_ready_and_new(self) -> None:
        for name, third in (
            ("not ready", self._pod("s2", ready="False")),
            ("older", self._pod("s2", revision="old")),
        ):
            with self.subTest(name):
                pods = [self._pod("s1"), third, self._pod("s3")]
                self.assertFalse(is_running(self._item(), pods, ["s3"]))

    def test_one_replica_alone_is_not_enough(self) -> None:
        pods = [self._pod("s1"), self._pod("s2"), self._pod("s3")]
        self.assertFalse(is_running(self._item(), pods, ["s2", "s3"]))

    def test_a_status_older_than_the_settings_says_nothing(self) -> None:
        pods = [self._pod("s1"), self._pod("s2"), self._pod("s3", ready="Unknown")]
        item = self._item()
        item["metadata"]["generation"] = 3
        self.assertFalse(is_running(item, pods, ["s3"]))

    def test_the_pod_of_another_workload_on_a_lost_server_does_not_count(self) -> None:
        other = self._pod("s3")
        other["metadata"]["labels"]["app"] = "proxy"
        pods = [self._pod("s1"), self._pod("s2"), self._pod("s4", ready="False")]
        self.assertFalse(is_running(self._item(), [*pods, other], ["s3"]))


if __name__ == "__main__":
    unittest.main()
