# covers: utils/roles/pod.py
from __future__ import annotations

import unittest
import unittest.mock as mock

from utils.kubernetes.errors import RenderError
from utils.roles.pod import (
    forced_mode,
    in_pods,
    pod_host,
    pod_target,
    service_of,
)

ROLE = "web-app-x"


class TestForcedMode(unittest.TestCase):
    def test_a_role_forces_its_own_containers_only(self) -> None:
        for scope, wanted in ((ROLE, "compose"), ("", "compose"), ("web-svc-y", "")):
            with self.subTest(scope):
                variables = {"compose_mode_force": "compose", "application_id": scope}
                self.assertEqual(wanted, forced_mode(variables, None, ROLE))

    def test_a_role_without_the_variable_forces_nothing(self) -> None:
        self.assertEqual("", forced_mode({"application_id": ROLE}, None, ROLE))


class TestInPods(unittest.TestCase):
    def test_the_mode_of_the_play_decides(self) -> None:
        for mode, expected in (
            ("kubernetes", True),
            (" kubernetes ", True),
            ("swarm", False),
            ("compose", False),
            (None, False),
        ):
            with self.subTest(mode):
                self.assertEqual(
                    expected, in_pods({"DEPLOYMENT_MODE": mode}, None, ROLE)
                )

    def test_a_forced_mode_counts_for_the_role_that_sets_it(self) -> None:
        for forced, role, expected in (
            ("compose", ROLE, False),
            ("compose", "svc-db-b", True),
            ("kubernetes", ROLE, True),
            ("", ROLE, True),
        ):
            with self.subTest(forced=forced, role=role):
                variables = {
                    "DEPLOYMENT_MODE": "kubernetes",
                    "compose_mode_force": forced,
                    "application_id": ROLE,
                }
                self.assertEqual(expected, in_pods(variables, None, role))

    def test_a_templated_mode_is_resolved_first(self) -> None:
        templar = mock.Mock()
        templar.template.side_effect = lambda value, **_: (
            "kubernetes" if value == "{{ MODE }}" else value
        )
        self.assertTrue(in_pods({"DEPLOYMENT_MODE": "{{ MODE }}"}, templar, ROLE))


class TestNames(unittest.TestCase):
    def test_the_main_service_goes_by_the_entity_name(self) -> None:
        services = {"x": {}, "worker": {}}
        self.assertEqual("worker", service_of(ROLE, "worker", services))
        self.assertEqual("x", service_of(ROLE, "application", services))

    def test_url_and_wrapper_name_the_same_workload(self) -> None:
        for service, label in (
            ("worker", "worker"),
            ("talk_signaling", "talk-signaling"),
        ):
            with self.subTest(service):
                self.assertEqual(f"{label}.{ROLE}.svc", pod_host(ROLE, service))
                self.assertEqual(f"{ROLE}/{label}", pod_target(ROLE, service))

    def test_a_service_that_makes_no_label_is_refused(self) -> None:
        for name in (pod_host, pod_target):
            with self.subTest(name.__name__), self.assertRaisesRegex(RenderError, ROLE):
                name(ROLE, "-")


if __name__ == "__main__":
    unittest.main()
