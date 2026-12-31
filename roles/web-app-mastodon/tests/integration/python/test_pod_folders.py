# covers: roles/web-app-mastodon/meta/** tests/integration/infrastructure/kubernetes/** tests/utils/pod_image.py utils/kubernetes/**

from __future__ import annotations

import unittest
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._folders import FoldersCase
from tests.utils.unprivileged import unprivileged

RUBY = ("mastodon", "sidekiq", "migrate")


class TestPodFolders(FoldersCase, unittest.TestCase):
    role = "web-app-mastodon"
    reads: ClassVar = dict.fromkeys(
        RUBY, ("/opt/mastodon/tmp/cache/bootsnap/load-path-cache",)
    )

    @unprivileged
    def test_files_of_the_image_stay_readable_in_the_folders_of_the_pod(self) -> None:
        self.assert_each_service_starts_with_its_folders_only()


if __name__ == "__main__":
    unittest.main()
