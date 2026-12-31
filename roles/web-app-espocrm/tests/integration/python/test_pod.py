# covers: roles/web-app-espocrm/** roles/sys-svc-compose/templates/** roles/sys-svc-rdbms/templates/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/templates/** roles/sys-ctl-mtn-rbac-sync/** tasks/utils/rbac/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** roles/web-app-espocrm/tests/integration/python/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from tests.integration.infrastructure.kubernetes import _render
from tests.integration.infrastructure.kubernetes._apache import ApacheStartCase
from tests.integration.infrastructure.kubernetes._hook import RoleMembersCase
from tests.integration.infrastructure.kubernetes._pod_tasks import (
    DATABASE_PASSWORD,
    PodTasks,
)
from tests.integration.infrastructure.kubernetes._volume import VolumeCase
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.kubernetes.compose import parse_env_file

ROLE = "web-app-espocrm"
TEMPLATES = PROJECT_ROOT / "roles" / ROLE / "templates"
FIXTURES = Path(__file__).parent / "fixtures"
WEB_SOCKET = "ESPOCRM_CONFIG_WEB_SOCKET_ZERO_M_Q_SUBMISSION_DSN"
NO_CAPTCHA = {"ESPOCRM_RECAPTCHA_KEY": "", "ESPOCRM_RECAPTCHA_SECRET": ""}


def pod_of(case: unittest.TestCase, **variables: str) -> PodTasks:
    """
    Args:
        case: the running test.
        variables: what it puts in place of variables of the role.

    Returns:
        The tasks of the role and the pod they enter.
    """
    given = {
        "ESPOCRM_LOCAL_CID": f"{ROLE}/espocrm",
        **NO_CAPTCHA,
        **variables,
    }
    return PodTasks(case, (ROLE, 0), "www-data:33", given)


class TestStartRights(ApacheStartCase, unittest.TestCase):
    role = ROLE
    service = "espocrm"


@unittest.skipUnless(os.geteuid() == 0, "only root can make a folder of another user")
class TestFirstStart(VolumeCase, unittest.TestCase):
    role = ROLE
    variables = NO_CAPTCHA

    def setUp(self) -> None:
        super().setUp()
        for name in ("data", "custom"):
            (self.volume / name).mkdir()
            (self.volume / name).chmod(0o777)

    def test_the_image_of_a_pod_installs_without_giving_files_away(self) -> None:
        entrypoint = self.root / "docker-entrypoint.sh"
        shutil.copy(FIXTURES / "entrypoint.sh", entrypoint)
        dockerfile = pod_of(self).render(read_text(str(TEMPLATES / "Dockerfile.j2")))
        for step in dockerfile.split("\n\n"):
            if step.startswith("RUN sed") and "chown" in step:
                subprocess.run(
                    ["sh", "-c", step.removeprefix("RUN ")],
                    env={
                        "PATH": os.environ["PATH"],
                        "ESPOCRM_ENTRYPOINT_SCRIPT_ORIGINAL": str(entrypoint),
                    },
                    check=True,
                )
        printed = self.enter(
            ["sh", "-c", 'cd "$1" && exec bash "$2"', "sh", self.volume, entrypoint]
        )
        self.assertEqual("seeded\n", printed)


class TestLiveMessages(unittest.TestCase):
    def test_the_app_reaches_the_port_the_websocket_service_listens_on(self) -> None:
        template = read_text(str(TEMPLATES / "env" / "websocket.j2"))
        sent_to = urlsplit(
            parse_env_file(pod_of(self).render(template), "")[WEB_SOCKET]
        )
        _, _, given = _render.render((ROLE, 0))
        service = load_yaml_str(given["text"])["services"][sent_to.hostname]
        self.assertIn(str(sent_to.port), service.get("expose", ()))


class TestTasksInThePod(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.config = Path(scratch.name) / "config-internal.php"
        shutil.copyfile(FIXTURES / self.config.name, self.config)
        self.pod = pod_of(self, ESPOCRM_CONFIG_FILE_PRIVATE=str(self.config))
        (self.pod.root / "php").symlink_to("/bin/true")

    def test_the_configuration_gets_the_database_of_the_deployment(self) -> None:
        values = {
            "host": self.pod.render("{{ lookup('database', application_id, 'host') }}"),
            "password": DATABASE_PASSWORD,
        }
        for key, value in values.items():
            self.pod.templar.available_variables["item"] = {"key": key, "value": value}
            self.pod.succeed("01_patch_config.yml")
            held = self.config.read_text()  # nocheck: cache-read  tempdir
            self.assertIn(f"'{key}' => '{value}'", held)

    def test_the_settings_are_written_as_the_user_of_the_pod(self) -> None:
        wanted = {"Check if config.php exists", "Write the EspoCRM settings"}
        ended = {
            word: done
            for name, done in self.pod.run("02_manager_ops.yml")
            for word in wanted
            if word in name
        }
        self.assertEqual(wanted, set(ended))
        for word, done in ended.items():
            self.assertEqual(0, done.returncode, f"{word}: {done.stderr}")


class TestRoleMembers(RoleMembersCase, unittest.TestCase):
    job = (ROLE, 0)
    file = "03_rbac.yml"
    user = "www-data:33"


if __name__ == "__main__":
    unittest.main()
