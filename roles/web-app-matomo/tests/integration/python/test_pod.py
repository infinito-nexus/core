# covers: roles/web-app-matomo/** roles/sys-svc-compose/templates/** roles/sys-svc-rdbms/templates/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/templates/** roles/sys-ctl-mtn-rbac-sync/** tasks/utils/rbac/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** roles/web-app-matomo/tests/integration/python/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.integration.infrastructure.kubernetes import _render
from tests.integration.infrastructure.kubernetes._apache import ApacheStartCase
from tests.integration.infrastructure.kubernetes._hook import RoleMembersCase
from tests.integration.infrastructure.kubernetes._pod_tasks import (
    DATABASE_PASSWORD,
    PodTasks,
)
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.kubernetes.compose import parse_env_file

ROLE = "web-app-matomo"
FILES = PROJECT_ROOT / "roles" / ROLE / "files"
TASKS = PROJECT_ROOT / "roles" / ROLE / "tasks"
PHP = Path(__file__).parent / "fixtures" / "php.sh"
VERSION = "    public const VERSION = '{}';\n"
INSTALLED = """[database]
host = "old"
username = "old"
password = "old"
dbname = "old"
[General]
trusted_hosts[] = "old"
"""


class TestStartRights(ApacheStartCase, unittest.TestCase):
    role = ROLE
    service = "matomo"


class TestInstallerJob(unittest.TestCase):
    def test_the_installer_runs_while_the_role_is_deployed(self) -> None:
        _, _, given = _render.render((ROLE, 0))
        bootstrap = load_yaml_str(given["text"])["services"]["bootstrap"]
        self.assertEqual(1, int(bootstrap["deploy"]["replicas"]))

    def test_a_token_the_role_stored_does_not_start_the_installer_again(self) -> None:
        template = read_text(str(FILES.parent / "templates" / "bootstrap.env.j2"))
        first, second = (
            PodTasks(
                self, (ROLE, 0), "www-data:33", {"matomo_token_value": token}
            ).render(template)
            for token in ("", "0123456789abcdef0123456789abcdef")
        )
        self.assertEqual(first, second)
        self.assertTrue(parse_env_file(first, "")["MATOMO_BOOTSTRAP_TOKEN_AUTH"])


class TestTasksInThePod(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.html = self.root / "html"
        self.config = self.html / "config" / "config.ini.php"
        self.config.parent.mkdir(parents=True)
        self.config.write_text(INSTALLED)
        self.pod = PodTasks(
            self,
            (ROLE, 0),
            "www-data:33",
            {
                "MATOMO_LOCAL_CID": f"{ROLE}/matomo",
                "MATOMO_HTML_DIR": str(self.html),
                "MATOMO_RELEASE_DIR": str(self.root / "release"),
            },
        )
        (self.pod.root / "php").symlink_to(PHP)
        (self.pod.root / "chown").symlink_to("/bin/true")

    def _held(self) -> str:
        return self.config.read_text()  # nocheck: cache-read  tempdir

    def test_the_database_of_the_configuration_follows_inside_the_pod(self) -> None:
        self.assertIn("PATCHED", self.pod.succeed("05_patch_database.yml"))
        self.assertIn(f"password = {DATABASE_PASSWORD}\n", self._held())
        self.assertNotIn("old", self._held().partition("[General]")[0])
        self.assertEqual("", self.pod.succeed("05_patch_database.yml"))

    def test_the_trusted_hosts_follow_inside_the_pod(self) -> None:
        self.assertIn("PATCHED", self.pod.succeed("06_patch_trusted_hosts.yml"))
        self.assertNotIn('trusted_hosts[] = "old"', self._held())
        self.assertEqual("", self.pod.succeed("06_patch_trusted_hosts.yml"))

    def test_the_superuser_and_its_token_are_made_as_the_user_of_the_pod(self) -> None:
        self.assertIn(
            "MATOMO_SUPERUSER_LOGIN", self.pod.succeed("utils/converge_superuser.yml")
        )
        self.assertIn("MATOMO_TOKEN_LOGIN", self.pod.succeed("utils/mint_token.yml"))

    def test_the_install_path_enters_the_pod_as_its_own_user(self) -> None:
        for tree in (self.root / "release", self.html):
            (tree / "core").mkdir(parents=True)
            (tree / "core" / "Version.php").write_text(VERSION.format("6.0.0"))
        printed = self.pod.succeed("03_install_path.yml", "Swarm", "Switch")
        self.assertIn("current 6.0.0", printed)
        self.assertIn("MATOMO_TWO_FACTOR_MODE", printed)

    def test_the_image_of_a_pod_brings_the_release_to_the_volume(self) -> None:
        release = self.root / "release"
        release.mkdir()
        (release / "matomo.php").write_text("new")
        dockerfile = self.pod.render(
            read_text(str(FILES.parent / "templates" / "Dockerfile.j2"))
        )
        subprocess.run(
            ["sh", "-c", dockerfile.rpartition("\nRUN ")[2]],
            env={**self.pod.env, "MATOMO_RELEASE_DIR": str(release)},
            check=True,
        )
        self.assertTrue((self.html / "matomo.php").is_file())


class TestRoleMembers(RoleMembersCase, unittest.TestCase):
    job = (ROLE, 0)
    file = "10_rbac.yml"
    user = "www-data:33"


if __name__ == "__main__":
    unittest.main()
