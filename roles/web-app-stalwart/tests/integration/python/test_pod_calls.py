# covers: roles/web-app-stalwart/** roles/sys-svc-container/files/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._enter import EnterCase

RESTARTS = {
    "tasks/05_tls/activate.yml",
    "tasks/11_oidc_restart.yml",
    "tasks/submission_restart.yml",
}
BUNDLE = "/etc/stalwart/webui.zip"


class TestPodCalls(EnterCase, unittest.TestCase):
    role = "web-app-stalwart"
    variant = 1
    facts: ClassVar = {
        "STALWART_WEBUI_LOCAL_FILE": __file__,
        "stalwart_jmap": {
            "methodResponses": [["", {"list": [{"directoryId": "internal"}]}, ""]]
        },
        "stalwart_jmap_body": "{}",
        "stalwart_jmap_url": "http://localhost/jmap/",
        "stalwart_jmap_user_password": "a-user:a-password",
        "stalwart_oidc_dir_id": "keycloak",
        "stalwart_oidc_restart_pending": True,
        "stalwart_store_exists": False,
        "stalwart_store_marked": False,
    }

    elsewhere: ClassVar = {
        "tasks/05_tls/activate.yml": 1,
        "tasks/11_oidc_restart.yml": 1,
        "tasks/12_import_mailu.yml": 2,
        "tasks/manager_ops.yml": 3,
        "tasks/store_guard.yml": 2,
        "tasks/submission_restart.yml": 1,
    }

    def test_every_call_reaches_a_pod_as_its_own_user(self) -> None:
        self.assertEqual(self.entered(), {"stalwart"})

    def test_each_file_that_restarts_stalwart_restarts_its_pod(self) -> None:
        restarted = {
            call.file
            for call in self.calls()
            if any(line.startswith("rollout restart") for line in call.asked)
        }
        self.assertLessEqual(RESTARTS, restarted)

    def test_the_web_interface_is_handed_to_the_pod_and_not_mounted(self) -> None:
        mounts = self.composed["stalwart"]["volumes"]
        self.assertFalse([mount for mount in mounts if BUNDLE in str(mount)])
        handed = [
            call.file
            for call in self.calls()
            if any(f"tee {BUNDLE}" in line for line in call.asked)
        ]
        self.assertEqual(handed, ["tasks/02_webadmin.yml"])


if __name__ == "__main__":
    unittest.main()
