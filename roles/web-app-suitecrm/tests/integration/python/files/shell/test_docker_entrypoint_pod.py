# covers: roles/web-app-suitecrm/** roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** roles/web-app-suitecrm/tests/integration/python/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import os
import unittest
from pathlib import Path

from tests.integration.infrastructure.kubernetes._volume import VolumeCase
from tests.utils.unprivileged import NOBODY
from utils import PROJECT_ROOT

ROLE = "web-app-suitecrm"
ENTRYPOINT = PROJECT_ROOT / "roles" / ROLE / "files" / "shell" / "docker-entrypoint.sh"
FIXTURES = Path(__file__).parent / "fixtures"
PINNED = "8.10.2"


@unittest.skipUnless(os.geteuid() == 0, "only root can make a folder of another user")
class TestSuiteCrmEntrypointInAPod(VolumeCase, unittest.TestCase):
    role = ROLE

    def setUp(self) -> None:
        super().setUp()
        for name in ("php", "zip"):
            (self.root / "tools" / name).symlink_to(FIXTURES / f"{name}.sh")
        self.seed = self.root / "seed"
        for folder in ("extensions", "logs", "public/legacy"):
            (self.seed / folder).mkdir(parents=True)
        (self.seed / "VERSION").write_text(f"{PINNED}\n")
        self.calls = self.root / "php.log"
        self.calls.touch()
        self.calls.chmod(0o666)

    def _start(self) -> str:
        """
        Returns:
            What the image served after its entrypoint succeeded.
        """
        return self.enter(
            ["sh", str(ENTRYPOINT), "echo", "served"],
            SUITECRM_APP_DIR=str(self.volume),
            SUITECRM_APP_VERSION=PINNED,
            SUITECRM_SAML_IDP_DESCRIPTOR_URL="",
            SUITECRM_SEED_DIR=str(self.seed),
            SUITECRM_WEB_GROUP="nogroup",
            SUITECRM_WEB_USER="nobody",
            STUB_FINALIZE_RC="0",
            STUB_PHP_LOG=str(self.calls),
            STUB_UPGRADE_RC="0",
            STUB_WARMUP_RC="0",
            STUB_WARMUP_SECONDS="0",
        )

    def test_the_app_is_copied_into_the_empty_volume_and_installed(self) -> None:
        self.assertEqual("served\n", self._start())
        self.assertTrue((self.volume / "VERSION").is_file())
        self.assertTrue((self.volume / "public" / "installed.flag").is_file())

    def test_the_next_start_ends_a_copy_that_was_cut_off(self) -> None:
        for tree in (self.seed, self.volume):
            (tree / "LICENSE.txt").touch(mode=0o444)
        os.chown(self.volume / "LICENSE.txt", NOBODY, NOBODY)
        self.assertEqual("served\n", self._start())

    def test_an_upgrade_leaves_the_folder_of_the_file_system_alone(self) -> None:
        self._start()
        (self.volume / "VERSION").write_text("8.9.1\n")
        (self.volume / "lost+found").mkdir(mode=0o700)
        self.assertEqual("served\n", self._start())
        told = self.calls.read_text()  # nocheck: cache-read  tempdir
        self.assertIn("suitecrm:app:upgrade-finalize", told)


if __name__ == "__main__":
    unittest.main()
