# covers: roles/web-app-bookwyrm/** roles/sys-svc-container/files/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._enter import EnterCase


class TestPodCalls(EnterCase, unittest.TestCase):
    role = "web-app-bookwyrm"
    pods: ClassVar = {"BOOKWYRM_SITE_LOCAL_CID": "bookwyrm"}
    facts: ClassVar = {
        "bookwyrm_site_stored": {"stdout": '{"pending": true, "site_name": ""}'}
    }

    def test_every_call_reaches_a_pod_as_its_own_user(self) -> None:
        self.assertEqual(self.entered(), {"bookwyrm"})


if __name__ == "__main__":
    unittest.main()
