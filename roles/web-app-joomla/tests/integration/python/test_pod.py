# covers: roles/web-app-joomla/** roles/sys-svc-compose/templates/** roles/sys-svc-rdbms/templates/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** roles/web-app-joomla/tests/integration/python/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import hashlib
import os
import tarfile
import tempfile
import unittest
from pathlib import Path

from tests.integration.infrastructure.kubernetes._apache import ApacheStartCase
from tests.integration.infrastructure.kubernetes._pod_tasks import (
    FIXTURES,
    PodTasks,
    settings,
)
from tests.integration.infrastructure.kubernetes._volume import VolumeCase
from utils import PROJECT_ROOT

ROLE = "web-app-joomla"
ENTRYPOINT = (
    PROJECT_ROOT / "roles" / ROLE / "files" / "shell" / "docker-entrypoint-joomla.sh"
)
STAND_INS = Path(__file__).parent / "fixtures"
VERSION = Path("libraries") / "src" / "Version.php"


class TestStartRights(ApacheStartCase, unittest.TestCase):
    role = ROLE
    service = "joomla"


@unittest.skipUnless(os.geteuid() == 0, "only root can make a folder of another user")
class TestFirstStart(VolumeCase, unittest.TestCase):
    role = ROLE

    def test_the_pod_copies_the_site_into_its_empty_volume(self) -> None:
        image = self.root / "image"
        (image / VERSION).parent.mkdir(parents=True)
        (image / VERSION).write_text("new")
        printed = self.enter(
            ["bash", str(ENTRYPOINT), "echo", "served"],
            IMAGE_SOURCE=str(image),
            JOOMLA_WEBROOT=str(self.volume),
            JOOMLA_INIT_READY_FILE=str(self.volume / ".ready"),
            JOOMLA_STOCK_ENTRYPOINT=str(STAND_INS / "entrypoint.sh"),
            HOSTNAME="joomla",
            TMPDIR=str(self.volume),
        )
        self.assertEqual("served\n", printed)
        self.assertTrue((self.volume / VERSION).is_file())


class TestCoreUpdate(unittest.TestCase):
    def test_a_downloaded_package_reaches_the_volume_with_all_its_folders(
        self,
    ) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        volume = root / "volume"
        volume.mkdir()
        (root / "new" / VERSION).parent.mkdir(parents=True)
        (root / "new" / VERSION).write_text("new")
        package = root / "package.tar.gz"
        with tarfile.open(package, "w:gz") as packed:
            packed.add(root / "new" / "libraries", arcname="libraries")
        with package.open("rb") as packed:
            digest = hashlib.file_digest(packed, "sha256").hexdigest()
        step = {
            "from": "6.2.1",
            "version": "6.2.2",
            "package": True,
            "sha256": digest,
        }
        pod = PodTasks(
            self,
            (ROLE, 0),
            "www-data:33",
            {
                "JOOMLA_LOCAL_CID": f"{ROLE}/joomla",
                "JOOMLA_UPGRADE_STAGING_DIR": str(root / "staging"),
                "JOOMLA_DOCROOT": str(volume),
                "joomla_core_step": step,
            },
        )
        pod.env |= settings(ROLE) | {
            "PACKAGE": str(package),
            "IMAGE_PATH": os.environ["PATH"],
        }
        (pod.root / "curl").symlink_to(STAND_INS / "curl.sh")
        (pod.root / "tar").symlink_to(FIXTURES / "tar.sh")
        pod.succeed("upgrade/step.yml")
        self.assertTrue((volume / VERSION).is_file())
        self.assertFalse((root / "staging").exists())


if __name__ == "__main__":
    unittest.main()
