# covers: roles/web-app-openproject/meta/services.yml roles/web-app-openproject/meta/volumes.yml roles/sys-svc-compose/files/shell/kubernetes/fill_volumes.sh tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-openproject/tests/integration/python/fixtures/**
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged

FIXTURES = Path(__file__).parent / "fixtures"


class TestWebRights(StartCase, unittest.TestCase):
    role = "web-app-openproject"
    service = "web"
    command = (str(FIXTURES / "rails.sh"),)
    files: ClassVar[dict[str, str]] = {"/app/config.ru": "of the image\n"}

    @unprivileged
    def test_what_the_image_writes_at_its_start_is_open_to_the_user_of_the_pod(
        self,
    ) -> None:
        _, done = self.start()
        self.assertEqual(
            (0, "of the image\n"), (done.returncode, done.stdout), done.stderr
        )


class TestWorkerRights(TestWebRights):
    service = "worker"


class TestCronRights(TestWebRights):
    service = "cron"


class TestSeederRights(TestWebRights):
    service = "seeder"


class TestProxyRights(TestWebRights):
    service = "proxy"
    command = (str(FIXTURES / "proxy.sh"),)
    files: ClassVar[dict[str, str]] = {
        "/app/docker/prod/Caddyfile.erb": "of the image\n"
    }


if __name__ == "__main__":
    unittest.main()
