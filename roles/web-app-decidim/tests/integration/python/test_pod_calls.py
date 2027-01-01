# covers: roles/web-app-decidim/** roles/sys-svc-container/files/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._enter import EnterCase


class TestPodCalls(EnterCase, unittest.TestCase):
    role = "web-app-decidim"
    pods: ClassVar = {"DECIDIM_LOCAL_CID": "decidim"}
    facts: ClassVar = {"decidim_design_assets": {"results": []}}

    elsewhere: ClassVar = {
        "tasks/01_setup.yml": 1,
    }

    def test_every_call_reaches_a_pod_as_its_own_user(self) -> None:
        self.assertEqual(self.entered(), {"decidim"})


if __name__ == "__main__":
    unittest.main()
