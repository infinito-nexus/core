# covers: roles/web-svc-collabora/meta/services.yml tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py tests/integration/infrastructure/kubernetes/fixtures/write_files.sh
from __future__ import annotations

import unittest
from typing import ClassVar

from tests.integration.infrastructure.kubernetes import _start
from tests.utils.unprivileged import unprivileged


class TestStartRights(_start.StartCase, unittest.TestCase):
    role = "web-svc-collabora"
    service = "collabora"
    command = (
        _start.WRITE_FILES,
        "/opt/cool/child-roots/1-AF566A1F",
        "/opt/cool/cache/previews",
        "/tmp/user",
    )
    files: ClassVar[dict[str, str]] = {
        "/opt/cool/child-roots/keep": "",
        "/opt/cool/cache/keep": "",
        "/tmp/keep": "",
    }

    @unprivileged
    def test_the_office_finds_a_place_for_documents_previews_and_its_profile(
        self,
    ) -> None:
        _, done = self.start()
        self.assertEqual((done.returncode, done.stdout), (0, "started\n"), done.stderr)


if __name__ == "__main__":
    unittest.main()
