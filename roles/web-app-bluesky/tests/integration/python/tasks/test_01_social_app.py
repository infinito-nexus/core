# covers: roles/web-app-bluesky/tasks/01_social_app.yml
from __future__ import annotations

import unittest

from tests.utils.git_fault import GitFaultCase
from utils.cache.files import read_text


class TestSocialAppClone(GitFaultCase, unittest.TestCase):
    def test_a_change_dropped_before_a_retry_is_still_reported(self) -> None:
        rc, output, pinned = self.run_clones(
            "roles/web-app-bluesky/tasks/01_social_app.yml",
            permanent=False,
            stale={"bluesky_social_app_theme_left": {"matched": 1}},
        )
        self.assertEqual(rc, 0, output)
        self.assertEqual(read_text(str(pinned)), "pinned")


if __name__ == "__main__":
    unittest.main()
