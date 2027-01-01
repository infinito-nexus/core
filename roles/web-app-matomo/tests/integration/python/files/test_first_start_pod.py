# covers: roles/web-app-matomo/** roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** roles/sys-svc-container/tests/integration/python/files/** tests/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import os
import unittest

from tests.integration.infrastructure.kubernetes._volume import VolumeCase
from tests.utils.unprivileged import NOBODY
from utils import PROJECT_ROOT

ROLE = "web-app-matomo"
SCRIPT = PROJECT_ROOT / "roles" / ROLE / "files" / "shell" / "first_start.sh"


@unittest.skipUnless(os.geteuid() == 0, "only root can make a folder of another user")
class TestFirstStartInAVolumeOfAnotherUser(VolumeCase, unittest.TestCase):
    role = ROLE

    def test_the_pod_copies_the_release_and_starts(self) -> None:
        release = self.root / "release"
        (release / "core").mkdir(parents=True)
        (release / "core" / "Version.php").write_text("6.0.0")
        (release / "matomo.php").write_text("tracker")
        printed = self.enter(
            ["sh", str(SCRIPT), "echo", "serving"],
            MATOMO_RELEASE_DIR=str(release),
            MATOMO_RUNTIME_OWNER=f"{NOBODY}:{NOBODY}",
        )
        self.assertEqual("serving\n", printed)
        for name in ("matomo.php", "core/Version.php"):
            self.assertEqual(NOBODY, (self.volume / name).stat().st_uid)


if __name__ == "__main__":
    unittest.main()
