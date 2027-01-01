# covers: roles/web-app-phpldapadmin/meta/services.yml roles/web-app-phpldapadmin/templates/env.j2 tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-phpldapadmin/tests/integration/python/fixtures/init-docker.sh roles/web-app-phpldapadmin/tests/integration/python/fixtures/frankenphp
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged
from utils.cache.files import read_text

FIXTURES = Path(__file__).parent / "fixtures"


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-phpldapadmin"
    service = "phpldapadmin"
    command = (str(FIXTURES / "init-docker.sh"),)
    env = "templates/env.j2"
    files: ClassVar[dict[str, str]] = {
        "/app/artisan": "the app of the image\n",
        "/app/.env": "APP_KEY=\n",
        "/usr/local/bin/frankenphp": read_text(str(FIXTURES / "frankenphp")),
    }

    @unprivileged
    def test_the_pod_runs_the_app_of_the_image_with_a_key_of_its_own(self) -> None:
        _, done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            done.stdout, "the app of the image\nAPP_KEY=made-at-the-start\n"
        )


if __name__ == "__main__":
    unittest.main()
