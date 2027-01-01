# covers: roles/web-app-matomo/** roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import os
import unittest

from tests.integration.infrastructure.kubernetes._volume import VolumeCase
from tests.utils.unprivileged import NOBODY
from utils import PROJECT_ROOT
from utils.cache.files import read_text

ROLE = "web-app-matomo"
SCRIPT = PROJECT_ROOT / "roles" / ROLE / "files" / "shell" / "upgrade_code.sh"
VERSION = "    public const VERSION = '{}';\n"


@unittest.skipUnless(os.geteuid() == 0, "only root can make a folder of another user")
class TestUpgradeInAVolumeOfAnotherUser(VolumeCase, unittest.TestCase):
    role = ROLE

    def test_the_pod_takes_over_the_release_of_a_newer_image(self) -> None:
        release = self.root / "release"
        for tree, version in ((release, "6.0.0"), (self.volume, "5.14.0")):
            (tree / "core").mkdir(parents=True)
            (tree / "core" / "Version.php").write_text(VERSION.format(version))
        (release / "plugins").mkdir()
        for path in (self.volume / "core", self.volume / "core" / "Version.php"):
            os.chown(path, NOBODY, NOBODY)
        (self.volume / "core" / "Version.php").chmod(0o444)
        printed = self.enter(
            ["sh", "-s", "--", str(release), str(self.volume), f"{NOBODY}:{NOBODY}"],
            read_text(str(SCRIPT)),
        )
        self.assertEqual("upgraded 5.14.0 6.0.0\n", printed)


if __name__ == "__main__":
    unittest.main()
