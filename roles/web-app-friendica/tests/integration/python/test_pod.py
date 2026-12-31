# covers: roles/web-app-friendica/** roles/sys-svc-compose/templates/** roles/sys-svc-rdbms/templates/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** roles/web-app-friendica/tests/integration/python/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from tests.integration.infrastructure.kubernetes._apache import ApacheStartCase
from tests.integration.infrastructure.kubernetes._pod_tasks import (
    DATABASE_PASSWORD,
    PodTasks,
    mounted,
)
from tests.utils.pod_image import PodImage
from tests.utils.unprivileged import unprivileged
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.kubernetes.compose import parse_env_file

ROLE = "web-app-friendica"
SERVICE = "friendica"
FIXTURES = Path(__file__).parent / "fixtures"


def pod_of(case: unittest.TestCase, **variables: str) -> PodTasks:
    """
    Args:
        case: the running test.
        variables: what it puts in place of variables of the role.

    Returns:
        The tasks of the role and the pod they enter.
    """
    given = {
        "FRIENDICA_LOCAL_CID": f"{ROLE}/{SERVICE}",
        "friendica_rbac_administrators": [],
        **variables,
    }
    return PodTasks(case, (ROLE, 0), "www-data:33", given)


class TestStartRights(ApacheStartCase, unittest.TestCase):
    role = ROLE
    service = SERVICE


class TestMail(unittest.TestCase):
    @unprivileged
    def test_the_start_leaves_the_mail_settings_of_the_image_alone(self) -> None:
        template = PROJECT_ROOT / "roles" / ROLE / "templates" / "env.j2"
        given = parse_env_file(pod_of(self).render(read_text(str(template))), "")
        files = {"/etc/aliases": "", "/etc/msmtprc": ""}
        image = PodImage(self, ROLE, SERVICE, files)
        done = image.run([str(FIXTURES / "setup_msmtp.sh")], "/", given, None)
        self.assertEqual("Friendica starts\n", done.stdout, done.stderr)

    def test_the_mail_settings_the_role_writes_reach_the_pod(self) -> None:
        settings = mounted((ROLE, 0), SERVICE)["/etc/msmtprc"]
        written = pod_of(self).staged("01_manager_ops.yml")
        self.assertIn(settings, written)
        others = int(written[settings]["mode"], 8) & 0o007
        self.assertFalse(others, "every user of the server reads the password")


class TestTasksInThePod(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        html = Path(scratch.name)
        self.config = html / "config"
        self.config.mkdir()
        self.local = self.config / "local.config.php"
        shutil.copyfile(FIXTURES / self.local.name, self.local)
        for name in ("VERSION", "friendica-init-sync.lock"):
            (html / name).touch()
        (html / "bin").mkdir()
        (html / "bin" / "console").symlink_to("/bin/true")
        self.addon = html / "addon" / "ldapauth" / "ldapauth.php"
        self.addon.parent.mkdir(parents=True)
        shutil.copyfile(FIXTURES / self.addon.name, self.addon)
        self.pod = pod_of(self, FRIENDICA_APPLICATION_DIR=str(html))
        (self.pod.root / "php").symlink_to("/bin/true")

    def test_the_settings_of_what_is_off_leave_the_volume(self) -> None:
        for name in ("ldapauth.config.php", "zz-infinito-design.config.php"):
            (self.config / name).touch()
        self.assertIn("REMOVED", self.pod.succeed("01_manager_ops.yml", "marker"))
        left = [path.name for path in self.config.iterdir()]
        self.assertEqual(["local.config.php"], left)

    def test_the_addon_is_patched_once_the_installation_ended(self) -> None:
        self.assertIn("PATCHED", self.pod.succeed("03_addons.yml"))
        held = self.addon.read_text()  # nocheck: cache-read  tempdir
        self.assertIn("return $user['user'] ?? $user;", held)
        self.assertIn("ALREADY", self.pod.succeed("03_addons.yml"))

    def test_the_configuration_gets_the_database_of_the_deployment(self) -> None:
        self.assertIn("PATCHED", self.pod.succeed("utils/patch/config.yml"))
        held = self.local.read_text()  # nocheck: cache-read  tempdir
        self.assertIn(f"'password' => '{DATABASE_PASSWORD}'", held)
        self.assertNotIn("old", held)


if __name__ == "__main__":
    unittest.main()
