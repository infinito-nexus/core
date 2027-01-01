# covers: roles/web-app-wordpress/** roles/sys-svc-compose/templates/** roles/sys-svc-rdbms/templates/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** roles/web-app-wordpress/tests/integration/python/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from tests.integration.infrastructure.kubernetes._apache import ApacheStartCase
from tests.integration.infrastructure.kubernetes._pod_tasks import PodTasks
from tests.integration.infrastructure.kubernetes._volume import VolumeCase
from tests.utils.unprivileged import NOBODY
from utils import PROJECT_ROOT
from utils.cache.files import read_text

ROLE = "web-app-wordpress"
CORE = PROJECT_ROOT / "roles" / ROLE / "files" / "shell" / "core"
SEED = "{{ lookup('file', WORDPRESS_SEED_SCRIPT) }}"
CONFIG = Path(__file__).parent / "fixtures" / "wp-config.php"


class TestStartRights(ApacheStartCase, unittest.TestCase):
    role = ROLE
    service = "wordpress"


class TestTasksInThePod(unittest.TestCase):
    def _run(self, file: str, **variables: str) -> None:
        PodTasks(self, (ROLE, 0), "www-data:33", variables).succeed(file)

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def test_the_configuration_gets_the_database_of_the_deployment(self) -> None:
        config = self.root / "wp-config.php"
        config.write_text(read_text(str(CONFIG)))
        self._run("01_patch_config.yml", WORDPRESS_CONFIG_PATH=str(config))
        text = config.read_text()  # nocheck: cache-read  the tasks write it anew
        self.assertNotIn("'old'", text)
        self.assertNotIn("DOMAIN_CURRENT_SITE", text)
        self.assertIn("'mariadb.svc-db-mariadb.svc:3306'", text)

    def test_the_staged_media_plugin_replaces_an_older_one(self) -> None:
        source, target = self.root / "staged", self.root / "plugins" / "s3-uploads"
        source.mkdir()
        target.mkdir(parents=True)
        (source / "new.php").touch()
        (target / "old.php").touch()
        self._run(
            "addons/s3-uploads.yml",
            WORDPRESS_USER=str(os.geteuid()),
            WORDPRESS_FILES_USER="www-data",
            WORDPRESS_S3_UPLOADS_SRC=str(source),
            WORDPRESS_S3_UPLOADS_DIR=str(target),
        )
        self.assertEqual([target / "new.php"], list(target.iterdir()))


@unittest.skipUnless(os.geteuid() == 0, "only root can make a folder of another user")
class TestCoreInAVolumeOfAnotherUser(VolumeCase, unittest.TestCase):
    role = ROLE

    def setUp(self) -> None:
        super().setUp()
        self.image = self.root / "image"
        for folder, version in ((self.image, "2"), (self.volume, "1")):
            part = folder / "wp-includes"
            part.mkdir(parents=True)
            (part / "version.php").write_text(version)
            os.chown(part, NOBODY, NOBODY)
            os.chown(part / "version.php", NOBODY, NOBODY)

    def _copy(self, script: str) -> None:
        folders = (str(self.image), str(self.volume))
        self.enter(["sh", "-s", "--", *folders, "www-data"], script)
        version = self.volume / "wp-includes" / "version.php"
        self.assertEqual("2", version.read_text())  # nocheck: cache-read  tempdir

    def test_the_pod_brings_an_older_core_up_to_the_image(self) -> None:
        self._copy(read_text(str(CORE / "copy.sh")))

    def test_the_pod_seeds_a_core_that_is_missing(self) -> None:
        self._copy(PodTasks(self, (ROLE, 0), "www-data:33", {}).render(SEED))


if __name__ == "__main__":
    unittest.main()
