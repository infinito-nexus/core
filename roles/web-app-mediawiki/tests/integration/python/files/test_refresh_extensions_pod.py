# covers: roles/web-app-mediawiki/** roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import os
import unittest

from tests.integration.infrastructure.kubernetes._volume import VolumeCase
from utils import PROJECT_ROOT
from utils.cache.files import read_text

ROLE = "web-app-mediawiki"
SCRIPT = PROJECT_ROOT / "roles" / ROLE / "files" / "shell" / "refresh_extensions.sh"


@unittest.skipUnless(os.geteuid() == 0, "only root can make a folder of another user")
class TestRefreshInAVolumeOfAnotherUser(VolumeCase, unittest.TestCase):
    role = ROLE

    def test_the_pod_replaces_the_extensions_of_an_older_version(self) -> None:
        image = self.root / "image"
        (image / "extensions" / "VisualEditor").mkdir(parents=True)
        printed = self.enter(
            ["bash", "-s", "--", str(image), str(self.volume), ".version", ".updated"],
            read_text(str(SCRIPT)),
            MEDIAWIKI_VERSION="1.47.0",
        )
        self.assertIn("REFRESHED", printed)
        self.assertTrue((self.volume / "VisualEditor").is_dir())


if __name__ == "__main__":
    unittest.main()
