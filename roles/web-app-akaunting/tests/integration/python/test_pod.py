# covers: roles/web-app-akaunting/** roles/sys-svc-compose/templates/** roles/sys-svc-rdbms/templates/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** roles/web-app-akaunting/tests/integration/python/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes import _render
from tests.integration.infrastructure.kubernetes._pod_tasks import (
    PodTasks,
    mounted,
    settings,
)
from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged
from utils.cache.yaml import load_yaml_str

ROLE = "web-app-akaunting"
SERVICE = "akaunting"
FIXTURES = Path(__file__).parent / "fixtures"
START = _render.ROLES / ROLE / "files" / "shell" / "pod" / "start.sh"


class TestStartRights(StartCase, unittest.TestCase):
    role = ROLE
    service = SERVICE
    env = "templates/env.j2"
    command = ("bash", str(START))
    folder = "/var/www/html"
    files: ClassVar[dict[str, str]] = {
        "/etc/apache2/mods-available/rewrite.load": "",
        "/etc/apache2/mods-enabled/alias.load": "",
        "/var/lib/apache2/module/enabled_by_admin/remoteip": "",
        "/var/www/html/index.php": "",
        "/var/www/html/storage/app/.gitignore": "",
    }
    tools = FIXTURES / "image"

    @unprivileged
    def test_apache_starts_with_its_modules_and_without_the_administrator(self) -> None:
        image, done = self.start()
        self.assertEqual("Apache serves\n", done.stdout, done.stderr)
        self.assertTrue((image.root / "var/www/html/storage/app/uploads").is_dir())


class TestTasksInThePod(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.marker = Path(scratch.name, "installed")
        self.pod = PodTasks(
            self,
            (ROLE, 0),
            "www-data:33",
            {
                "AKAUNTING_LOCAL_CID": f"{ROLE}/{SERVICE}",
                "AKAUNTING_POD_MARKER": str(self.marker),
                "akaunting_document_logo": {"content": ""},
            },
        )
        self.pod.env |= settings(ROLE)
        (self.pod.root / "php").symlink_to(FIXTURES / "php.sh")

    def _install(self) -> tuple[int, str]:
        self.assertIn("setup/kubernetes.yml", self.pod.includes("01_setup.yml"))
        [(_, done)] = self.pod.run("setup/kubernetes.yml")
        return done.returncode, done.stdout

    def test_the_deploy_stages_the_script_that_starts_the_pod(self) -> None:
        script = mounted((ROLE, 0), SERVICE)["/opt/infinito/start.sh"]
        written = self.pod.staged("utils/stack/stage.yml")
        self.assertIn(script, written)
        self.assertEqual(str(START), self.pod.render(written[script]["src"]))

    def test_the_first_deploy_installs_and_the_next_one_does_not(self) -> None:
        self.assertEqual((0, "installed by artisan\nINSTALLED\n"), self._install())
        self.assertEqual((0, "PRESENT\n"), self._install())

    def test_a_failed_install_is_tried_again(self) -> None:
        self.pod.env["PHP_FAILS"] = "1"
        code, _ = self._install()
        self.assertNotEqual(0, code)
        self.assertFalse(self.marker.exists())

    def test_the_tasks_ask_the_pod_for_no_other_user(self) -> None:
        for file in ("01_setup.yml", "02_settings.yml"):
            self.pod.succeed(file)


class TestImage(unittest.TestCase):
    def test_the_build_goes_to_the_registry_the_servers_pull_from(self) -> None:
        _, _, model = _render.render((ROLE, 0))
        service = load_yaml_str(model["text"])["services"][SERVICE]
        self.assertIn("build", service)
        registry, _, _ = service["image"].partition("/")
        self.assertEqual(_render.RUNTIME["variables"]["KUBERNETES_REGISTRY"], registry)


if __name__ == "__main__":
    unittest.main()
