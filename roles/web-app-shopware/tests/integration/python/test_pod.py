# covers: roles/web-app-shopware/** roles/sys-svc-compose/templates/** roles/sys-svc-rdbms/templates/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/templates/** roles/sys-ctl-mtn-rbac-sync/** tasks/utils/rbac/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** roles/web-app-shopware/tests/integration/python/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._hook import RoleMembersCase
from tests.integration.infrastructure.kubernetes._pod_tasks import PodTasks
from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged

ROLE = "web-app-shopware"
USER = "www-data:82"
FIXTURES = Path(__file__).parent / "fixtures"
HOME = "/usr/share/opensearch"


class TestSearchStartRights(StartCase, unittest.TestCase):
    role = ROLE
    service = "opensearch"
    env = "templates/env/opensearch.j2"
    command = (str(FIXTURES / "opensearch.sh"),)
    folder = HOME
    files: ClassVar[dict[str, str]] = {f"{HOME}/config/opensearch.yml": ""}

    @unprivileged
    def test_the_search_starts_without_a_limit_no_pod_can_raise(self) -> None:
        _, done = self.start()
        self.assertEqual("OpenSearch serves\n", done.stdout, done.stderr)
        self.assertEqual("", done.stderr)


class TestTasksInThePod(unittest.TestCase):
    def test_the_tasks_ask_the_pod_for_no_other_user(self) -> None:
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        given = {
            "SHOPWARE_ROOT": root.name,
            "SHOPWARE_WEB_LOCAL_CID": f"{ROLE}/web",
            "keycloak_subject": "a-subject",
        }
        pod = PodTasks(self, (ROLE, 0), USER, given)
        (pod.root / "php").symlink_to(FIXTURES / "console.sh")
        for file in (
            "01_admin.yml",
            "05_design.yml",
            "setup/oidc.yml",
            "cleanup/oidc.yml",
        ):
            pod.succeed(file)


class TestRoleMembers(RoleMembersCase, unittest.TestCase):
    job = (ROLE, 0)
    file = "06_rbac.yml"
    user = USER


if __name__ == "__main__":
    unittest.main()
