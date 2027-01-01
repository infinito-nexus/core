# covers: roles/web-app-snipe-it/** roles/sys-svc-compose/templates/** roles/sys-svc-rdbms/templates/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/templates/** roles/sys-ctl-mtn-rbac-sync/** tasks/utils/rbac/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** roles/web-app-snipe-it/tests/integration/python/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes import _translate
from tests.integration.infrastructure.kubernetes._hook import RoleMembersCase
from tests.integration.infrastructure.kubernetes._pod_tasks import PodTasks
from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged
from utils.cache.yaml import load_yaml_all_str

ROLE = "web-app-snipe-it"
SERVICE = "snipe-it"
ADAPTER = "snipeitmcp"
FIXTURES = Path(__file__).parent / "fixtures"
CODE = "/var/www/html"


class TestStartRights(StartCase, unittest.TestCase):
    role = ROLE
    service = SERVICE
    folder = CODE
    command = (str(FIXTURES / "startup.sh"),)
    files: ClassVar[dict[str, str]] = {
        f"{CODE}/bootstrap/cache/packages.php": "",
        f"{CODE}/database/migrations/create_users.php": "",
        f"{CODE}/storage/framework/views/.gitignore": "",
        f"{CODE}/storage/logs/.gitignore": "",
        f"{CODE}/vendor/create_oauth.php": "",
    }

    @unprivileged
    def test_the_startup_script_of_the_image_reaches_apache(self) -> None:
        _, done = self.start()
        self.assertEqual("Apache serves\n", done.stdout, done.stderr)


class TestAdapter(unittest.TestCase):
    def test_the_adapter_runs_beside_the_app(self) -> None:
        _, manifests, refused = _translate.translate((ROLE, 1))
        self.assertEqual("", refused)
        pods = {
            item["metadata"]["name"]: item["spec"]["template"]["spec"]
            for item in load_yaml_all_str(manifests)
            if item["kind"] == "Deployment"
        }
        for name in (SERVICE, ADAPTER):
            for container in pods[name]["containers"]:
                self.assertTrue(container["securityContext"]["runAsNonRoot"], name)


class TestTasksInThePod(unittest.TestCase):
    def test_the_adapter_gets_its_token_without_a_change_of_owners(self) -> None:
        pod = PodTasks(
            self,
            (ROLE, 0),
            "apache:100",
            {
                "MCP_UPSTREAM_CURRENT_KEY": "",
                "SNIPEIT_IDENTITY_LOCAL_CID": f"{ROLE}/{SERVICE}",
            },
        )
        (pod.root / "php").symlink_to("/bin/true")
        pod.succeed("utils/mcp_mint.yml")


class TestRoleMembers(RoleMembersCase, unittest.TestCase):
    job = (ROLE, 0)
    file = "06_rbac.yml"
    user = "apache:100"


if __name__ == "__main__":
    unittest.main()
