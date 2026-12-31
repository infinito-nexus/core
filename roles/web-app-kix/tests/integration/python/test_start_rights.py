# covers: roles/web-app-kix/meta/services.yml roles/web-app-kix/meta/volumes.yml tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-kix/tests/integration/python/fixtures/**
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged

FIXTURES = Path(__file__).parent / "fixtures"


class TestBackendRights(StartCase, unittest.TestCase):
    role = "web-app-kix"
    service = "backend"
    command = (str(FIXTURES / "backend.sh"),)
    files: ClassVar[dict[str, str]] = {"/opt/kix/RELEASE": "of the image\n"}

    @unprivileged
    def test_what_the_image_writes_at_its_start_is_open_to_the_user_of_the_pod(
        self,
    ) -> None:
        _, done = self.start()
        self.assertEqual(
            (0, "of the image\n"), (done.returncode, done.stdout), done.stderr
        )


class TestFrontendRights(TestBackendRights):
    service = "frontend"
    command = (str(FIXTURES / "frontend.sh"),)
    files: ClassVar[dict[str, str]] = {
        "/opt/kix/dist.d/server/index.js": "of the image\n"
    }


class TestProxyRights(TestBackendRights):
    service = "proxy"
    command = (str(FIXTURES / "proxy.sh"),)
    files: ClassVar[dict[str, str]] = {"/etc/nginx/nginx.conf": "of the image\n"}


if __name__ == "__main__":
    unittest.main()
