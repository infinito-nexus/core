# covers: roles/web-app-jitsi/** roles/sys-svc-container/files/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._enter import EnterCase


class TestPodCalls(EnterCase, unittest.TestCase):
    role = "web-app-jitsi"
    variant = 1
    pods: ClassVar = {"JITSI_PROSODY_LOCAL_CID": "prosody"}
    accounts: ClassVar = {"prosody": 100}

    def test_every_call_reaches_a_pod_as_its_own_user(self) -> None:
        self.assertEqual(self.entered(), {"prosody"})


if __name__ == "__main__":
    unittest.main()
