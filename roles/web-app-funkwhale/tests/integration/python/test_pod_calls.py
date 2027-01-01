# covers: roles/web-app-funkwhale/** roles/sys-svc-container/files/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._enter import EnterCase


class TestPodCalls(EnterCase, unittest.TestCase):
    role = "web-app-funkwhale"
    pods: ClassVar = {"FUNKWHALE_API_LOCAL_CID": "api"}
    facts: ClassVar = {
        "funkwhale_admin_state": {
            "stdout": "FUNKWHALE_ADMIN=MISSING\nFUNKWHALE_ADMIN=DRIFT"
        },
        "funkwhale_design_stored": {"stdout": '{"pending": true, "instance_name": ""}'},
    }

    def test_every_call_reaches_a_pod_as_its_own_user(self) -> None:
        self.assertEqual(self.entered(), {"api"})


if __name__ == "__main__":
    unittest.main()
