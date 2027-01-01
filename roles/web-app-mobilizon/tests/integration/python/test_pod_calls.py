# covers: roles/web-app-mobilizon/** roles/sys-svc-container/files/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._enter import EnterCase


class TestPodCalls(EnterCase, unittest.TestCase):
    role = "web-app-mobilizon"
    pods: ClassVar = {"MOBILIZON_LOCAL_CID": "mobilizon"}
    facts: ClassVar = {
        "item": {
            "role": "administrator",
            "user": {"email": "a@b.c", "password": "p", "username": "a"},
        },
        "mobilizon_design": {"changed": True},
    }

    elsewhere: ClassVar = {
        "tasks/02_reload_design.yml": 1,
    }

    def test_every_call_reaches_a_pod_as_its_own_user(self) -> None:
        self.assertEqual(self.entered(), {"mobilizon"})

    def test_the_new_settings_are_loaded_by_a_restart(self) -> None:
        restarts = [
            call
            for call in self.calls()
            if call.file == "tasks/02_reload_design.yml" and "Restart" in call.name
        ]
        asked = [line for call in restarts for line in call.asked]
        self.assertTrue(
            [line for line in asked if line.startswith("rollout restart")], asked
        )


if __name__ == "__main__":
    unittest.main()
