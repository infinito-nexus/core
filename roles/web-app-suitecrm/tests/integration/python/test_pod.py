# covers: roles/web-app-suitecrm/** roles/sys-svc-compose/templates/** roles/sys-svc-rdbms/templates/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/templates/** roles/sys-ctl-mtn-rbac-sync/** tasks/utils/rbac/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** roles/web-app-suitecrm/tests/integration/python/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.integration.infrastructure.kubernetes._apache import ApacheStartCase
from tests.integration.infrastructure.kubernetes._hook import RoleMembersCase
from tests.integration.infrastructure.kubernetes._pod_tasks import PodTasks

ROLE = "web-app-suitecrm"
USER = "www-data:33"


class TestStartRights(ApacheStartCase, unittest.TestCase):
    role = ROLE
    service = "suitecrm"


class TestTasksInThePod(unittest.TestCase):
    def test_the_tasks_ask_the_pod_for_no_other_user(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        app = Path(scratch.name)
        (app / "logs").mkdir()
        given = {
            "SUITECRM_APP_DIR": str(app),
            "suitecrm_design_assets": {"results": [{"content": ""}] * 2},
        }
        pod = PodTasks(self, (ROLE, 0), USER, given)
        (pod.root / "php").symlink_to("/bin/true")
        for file in ("01_manager_ops.yml", "02_design.yml"):
            pod.succeed(file)


class TestRoleMembers(RoleMembersCase, unittest.TestCase):
    job = (ROLE, 0)
    file = "03_rbac.yml"
    user = USER


if __name__ == "__main__":
    unittest.main()
