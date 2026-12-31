# covers: utils/kubernetes/probe/pods.py
from __future__ import annotations

import unittest
from typing import Any

from utils.kubernetes.probe.pods import (
    ending,
    hindrance,
    names_refusal,
    ready_address,
)

CHECK = "infinito-check"
RESOLVER, DOMAIN = "10.43.0.10", "cluster.local"


def _refusal(given: str) -> str:
    return names_refusal(given, CHECK, "x.example", RESOLVER, DOMAIN)


class TestNamesRefusal(unittest.TestCase):
    def test_each_value_that_differs_is_named_with_the_one_in_use(self) -> None:
        for given, named, unnamed in (
            ("nameserver 10.96.0.10\n", "DNS_RESOLVER is 10.43.0.10", "DOMAIN"),
            (
                f"search {CHECK}.svc.k8s.example svc.k8s.example\n",
                "DOMAIN is cluster.local, this cluster uses k8s.example",
                "RESOLVER",
            ),
        ):
            with self.subTest(given):
                self.assertIn(named, _refusal(given))
                self.assertNotIn(unnamed, _refusal(given))

    def test_one_of_two_servers_is_enough(self) -> None:
        given = f"nameserver 169.254.25.10\nnameserver {RESOLVER}\n"
        self.assertNotIn("NETWORK_KUBERNETES", _refusal(given))

    def test_a_name_service_that_answers_nothing_is_no_wrong_value(self) -> None:
        self.assertNotIn("NETWORK_KUBERNETES", _refusal(""))
        self.assertIn(RESOLVER, _refusal(""))


def _pod(**status: Any) -> dict[str, Any]:
    return {"status": status}


class TestReadings(unittest.TestCase):
    def test_a_pod_that_is_not_ready_does_not_hide_the_one_that_is(self) -> None:
        evicted = _pod(phase="Failed")
        starting = _pod(
            podIP="10.42.0.8", conditions=[{"type": "Ready", "status": "False"}]
        )
        ready = _pod(
            podIP="10.42.0.9", conditions=[{"type": "Ready", "status": "True"}]
        )
        self.assertEqual("10.42.0.9", ready_address([evicted, starting, ready]))
        self.assertIsNone(ready_address([evicted, starting]))
        self.assertIsNone(ready_address([]))

    def test_a_container_that_waits_says_more_than_the_state_of_its_pod(self) -> None:
        condition = {"type": "Ready", "status": "False", "message": "not ready"}
        waiting = {"reason": "ErrImagePull", "message": "connection refused"}
        for field in ("initContainerStatuses", "containerStatuses"):
            with self.subTest(field):
                pod = _pod(
                    conditions=[condition], **{field: [{"state": {"waiting": waiting}}]}
                )
                self.assertEqual("ErrImagePull: connection refused", hindrance([pod]))
        self.assertEqual("not ready", hindrance([_pod(conditions=[condition])]))
        self.assertEqual("the cluster names no reason", hindrance([]))

    def test_only_a_container_of_the_asked_list_ends(self) -> None:
        running = {"state": {"running": {}}}
        ended = {"state": {"terminated": {"exitCode": 0}}}
        pod = _pod(initContainerStatuses=[ended], containerStatuses=[running])
        self.assertEqual({"exitCode": 0}, ending([pod], "initContainerStatuses"))
        self.assertIsNone(ending([pod], "containerStatuses"))
        self.assertIsNone(ending([_pod(phase="Failed")], "containerStatuses"))


if __name__ == "__main__":
    unittest.main()
