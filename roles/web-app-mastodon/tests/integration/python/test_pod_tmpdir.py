# covers: roles/web-app-mastodon/** tests/integration/infrastructure/kubernetes/** tests/utils/pod_image.py plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._ruby import RubyTmpdirCase
from tests.utils.unprivileged import unprivileged


class TestPodTmpdir(RubyTmpdirCase, unittest.TestCase):
    role = "web-app-mastodon"
    services = ("mastodon", "sidekiq", "migrate")
    home = "/opt/mastodon"
    files: ClassVar = {"/opt/mastodon/tmp/cache/bootsnap/load-path-cache": "compiled"}

    @unprivileged
    def test_ruby_takes_the_folder_for_temporary_files_that_the_pod_gives_it(
        self,
    ) -> None:
        self.assert_ruby_writes_into_the_folder_of_the_pod()


if __name__ == "__main__":
    unittest.main()
