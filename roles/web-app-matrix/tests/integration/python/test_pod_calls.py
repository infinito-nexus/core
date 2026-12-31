# covers: roles/web-app-matrix/** roles/sys-svc-container/files/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._enter import EnterCase

REALIGN = "tasks/flavor/compose/utils/realign_synapse_password.yml"
PROGRAM = "UPDATE users SET password_hash"


class TestPodCalls(EnterCase, unittest.TestCase):
    role = "web-app-matrix"
    variant = 2
    facts: ClassVar = {
        "item": {"bridge_name": "signal", "appservice_port": 29328},
        "matrix_password_hash": {"stdout": "a-hash"},
        "realign_localpart": "chatgptbot",
        "realign_password": "a-password",
    }

    elsewhere: ClassVar = {
        "tasks/flavor/ansible/06_proxy_wiring.yml": 6,
        "tasks/flavor/compose/01_docker.yml": 1,
        "tasks/flavor/compose/utils/realign_synapse_password.yml": 1,
    }

    def test_every_call_reaches_a_pod_as_its_own_user(self) -> None:
        self.assertEqual(self.entered(), {"synapse"})

    def test_the_password_is_changed_from_the_pod_of_synapse(self) -> None:
        asked = [
            line
            for call in self.calls()
            if call.file == REALIGN
            for line in call.asked
            if PROGRAM in line
        ]
        self.assertEqual(len(asked), 1)
        self.assertIn("deployment/synapse", asked[0])

    def test_synapse_reaches_each_bridge_on_a_declared_port(self) -> None:
        bridges = self.templar.template(
            self.templar.available_variables["MATRIX_BRIDGES"]
        )
        self.assertTrue(bridges)
        for bridge in bridges:
            with self.subTest(bridge=bridge["bridge_name"]):
                service = self.composed[f"mautrix-{bridge['bridge_name']}"]
                self.assertEqual(
                    list(map(str, service.get("expose", ()))),
                    [str(bridge["appservice_port"])],
                )


if __name__ == "__main__":
    unittest.main()
