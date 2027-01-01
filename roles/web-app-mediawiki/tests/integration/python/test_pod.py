# covers: roles/web-app-mediawiki/** roles/sys-svc-compose/templates/** roles/sys-svc-rdbms/templates/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** roles/web-app-mediawiki/tests/integration/python/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import os
import subprocess
import tarfile
import tempfile
import unittest
import uuid
from pathlib import Path

from tests.integration.infrastructure.kubernetes._apache import ApacheStartCase
from tests.integration.infrastructure.kubernetes._pod_tasks import PodTasks
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

ROLE = "web-app-mediawiki"
FILES = PROJECT_ROOT / "roles" / ROLE / "files"
TASKS = PROJECT_ROOT / "roles" / ROLE / "tasks"
PHP = Path(__file__).parent / "fixtures" / "php.sh"


class TestStartRights(ApacheStartCase, unittest.TestCase):
    role = ROLE
    service = "mediawiki"


class TestTasksInThePod(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.html = self.root / "html"
        (self.html / "extensions").mkdir(parents=True)
        variables = {
            "MEDIAWIKI_LOCAL_CID": f"{ROLE}/mediawiki",
            "MEDIAWIKI_LOCAL_PASSWORD_LOGIN": True,
            "MEDIAWIKI_HTML_DIR": str(self.html),
            "MEDIAWIKI_BUNDLED_DIR": str(self.root / "bundled"),
        }
        self.pod = PodTasks(self, (ROLE, 0), "www-data:33", variables)
        self.pod.env |= {"WIKI": str(self.root), "MEDIAWIKI_VERSION": "1.47.0"}
        (self.pod.root / "php").symlink_to(PHP)

    def _script(self, script: str, *arguments: str, **variables: str) -> str:
        done = subprocess.run(
            ["bash", str(FILES / script), *arguments],
            env={
                **self.pod.env,
                "MW_CID": f"{ROLE}/mediawiki",
                "DEPLOYMENT_MODE": "kubernetes",
                **variables,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, done.returncode, done.stderr)
        return done.stdout

    def test_an_empty_database_is_installed_once_and_updated_each_time(self) -> None:
        [install] = self.pod.includes("03_install.yml")
        self.pod.succeed(install)
        self.pod.succeed(install)
        calls = (self.root / "calls").read_text()  # nocheck: cache-read  tempdir
        self.assertEqual(["sql", "install", "update", "sql", "update"], calls.split())
        given = (self.root / "passwords").read_text()  # nocheck: cache-read  tempdir
        expected = (
            "{{ lookup('database', application_id, 'password') }}",
            "{{ MEDIAWIKI_ADMINISTRATOR_PASSWORD }}",
        )
        self.assertEqual([self.pod.render(item) for item in expected], given.split())

    def test_the_administrator_is_made_inside_the_pod(self) -> None:
        self.assertIn("was created", self.pod.succeed("04_admin.yml"))

    def test_the_image_of_a_pod_brings_its_extensions_for_a_new_version(self) -> None:
        bundled, held = self.html / "extensions", self.root / "volume"
        (bundled / "VisualEditor").mkdir()
        (bundled / "VisualEditor" / "extension.json").write_text("new")
        dockerfile = self.pod.render(
            read_text(str(TASKS.parent / "templates" / "Dockerfile.j2"))
        )
        subprocess.run(["sh", "-c", dockerfile.rpartition("\nRUN ")[2]], check=True)
        bundled.rename(held)
        bundled.mkdir()
        (bundled / ".infinito-mediawiki-version").write_text("1.46.0\n")
        self.assertIn(
            "REFRESHED:1.46.0->1.47.0", self.pod.succeed("utils/refresh_extensions.yml")
        )
        self.assertTrue((bundled / "VisualEditor" / "extension.json").is_file())

    def test_a_downloaded_extension_reaches_the_pod(self) -> None:
        name = f"Lab{uuid.uuid4().hex}"
        manifest = self.root / name / "extension.json"
        manifest.parent.mkdir()
        manifest.write_text("{}")
        archive = self.root / f"{name}.tar.gz"
        with tarfile.open(archive, "w:gz") as packed:
            packed.add(manifest.parent, arcname=name)
        given = {
            "EXT_NAME": name,
            "EXT_TARBALL": str(archive),
            "MEDIAWIKI_HTML_DIR": str(self.html),
            "MEDIAWIKI_USER": str(os.geteuid()),
        }
        self.assertIn(
            f"INSTALLED:{name}", self._script("install/extension.sh", **given)
        )
        self.assertTrue((self.html / "extensions" / name / "extension.json").is_file())

    def test_the_composer_helpers_reach_the_pod(self) -> None:
        helpers = self.root / "helpers"
        helpers.mkdir()
        (helpers / "composer_install.sh").write_text('echo "$3 for $2"\n')
        staged = Path("/tmp/composer_install.sh")
        self.addCleanup(staged.unlink, missing_ok=True)
        printed = self._script(
            "shell/composer_install_extension.sh",
            "www-data",
            str(self.html),
            "Lab",
            "REL1_47",
            MEDIAWIKI_EXT_HELPER_DIR=str(helpers),
        )
        self.assertEqual("Lab for REL1_47\n", printed)

    def test_the_translation_service_in_the_cluster_is_accepted(self) -> None:
        check, *_ = load_yaml_any(str(TASKS / "addons" / "MachineTranslation.yml"))
        for condition in check["ansible.builtin.assert"]["that"]:
            with self.subTest(condition):
                self.assertTrue(self.pod.render(f"{{{{ {condition} }}}}"))


if __name__ == "__main__":
    unittest.main()
