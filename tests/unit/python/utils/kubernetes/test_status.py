# covers: utils/kubernetes/cluster.py utils/kubernetes/status.py
from __future__ import annotations

import unittest
from typing import Any

from utils.kubernetes.cluster import ClusterError
from utils.kubernetes.status import current, is_running, troubles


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


if __name__ == "__main__":
    unittest.main()
