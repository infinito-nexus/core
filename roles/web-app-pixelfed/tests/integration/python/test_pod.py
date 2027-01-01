# covers: roles/web-app-pixelfed/** roles/sys-svc-compose/templates/** roles/sys-svc-rdbms/templates/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/templates/** roles/sys-ctl-mtn-rbac-sync/** tasks/utils/rbac/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** roles/web-app-pixelfed/tests/integration/python/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._hook import RoleMembersCase
from tests.integration.infrastructure.kubernetes._pod_tasks import PodTasks
from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged

ROLE = "web-app-pixelfed"
USER = "www-data:33"
FIXTURES = Path(__file__).parent / "fixtures"
CODE = "/var/www/html"
FILES = {
    f"{CODE}/bootstrap/cache/packages.php": "",
    f"{CODE}/public/index.php": "",
    f"{CODE}/storage/framework/views/.gitignore": "",
}


class TestStartRights(StartCase, unittest.TestCase):
    role = ROLE
    service = "pixelfed"
    folder = CODE
    command = (str(FIXTURES / "frankenphp.sh"),)
    files: ClassVar[dict[str, str]] = {
        **FILES,
        "/etc/ssl/healthcheck/.keep": "",
        "/usr/local/bin/frankenphp": "",
    }

    @unprivileged
    def test_the_start_of_the_image_reaches_the_web_server(self) -> None:
        _, done = self.start()
        self.assertEqual("FrankenPHP serves\n", done.stdout, done.stderr)


class TestWorkerRights(StartCase, unittest.TestCase):
    role = ROLE
    service = "worker"
    folder = CODE
    command = (str(FIXTURES / "horizon.sh"),)
    files = FILES

    @unprivileged
    def test_the_start_of_the_image_reaches_the_queue(self) -> None:
        _, done = self.start()
        self.assertEqual("Horizon runs\n", done.stdout, done.stderr)


class TestTasksInThePod(unittest.TestCase):
    def test_the_tasks_ask_the_pod_for_no_other_user(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        storage = Path(scratch.name, "storage")
        storage.mkdir()
        (storage.parent / "public").mkdir()
        pod = PodTasks(
            self,
            (ROLE, 0),
            USER,
            {
                "PIXELFED_LOCAL_CID": f"{ROLE}/pixelfed",
                "PIXELFED_STORAGE_DIR": str(storage),
                "pixelfed_migrate_argv": "{{ ['container', 'exec', '-u', PIXELFED_APP_USER, PIXELFED_LOCAL_CID, 'php', 'artisan', 'migrate'] }}",
            },
        )
        for name in ("php", "ps"):
            (pod.root / name).symlink_to(FIXTURES / f"{name}.sh")
        (pod.root / ".profile").symlink_to(FIXTURES / "profile.sh")
        pod.env |= {"HOME": str(pod.root)}
        for file in ("02_bootstrap.yml", "03_administrator.yml", "05_design.yml"):
            ended = pod.run(file)
            self.assertTrue(ended)
            for name, done in ended:
                with self.subTest(name):
                    self.assertNotIn("cannot switch to", done.stderr)
                    if "marker exists" not in name:
                        self.assertEqual(0, done.returncode, done.stderr)
        self.assertTrue((storage / ".docker.init").exists())


class TestRoleMembers(RoleMembersCase, unittest.TestCase):
    job = (ROLE, 1)
    file = "06_rbac.yml"
    user = "mysql:999"


if __name__ == "__main__":
    unittest.main()
