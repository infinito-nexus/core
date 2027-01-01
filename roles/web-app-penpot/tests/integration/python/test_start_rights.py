# covers: roles/web-app-penpot/meta/services.yml roles/web-app-penpot/meta/volumes.yml roles/web-app-penpot/templates/env.j2 roles/sys-svc-compose/files/shell/kubernetes/fill_volumes.sh tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-penpot/tests/integration/python/fixtures/frontend.sh roles/web-app-penpot/tests/integration/python/fixtures/scratch.sh
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged

FIXTURES = Path(__file__).parent / "fixtures"


class TestFrontendRights(StartCase, unittest.TestCase):
    role = "web-app-penpot"
    service = "frontend"
    command = (str(FIXTURES / "frontend.sh"),)
    env = "templates/env.j2"
    files: ClassVar[dict[str, str]] = {
        "/etc/nginx/mime.types": "types of the image\n",
        "/etc/nginx/nginx.conf": "settings of the image\n",
        "/etc/nginx/overrides/http.d/resolvers.conf": "",
        "/tmp/nginx.conf.template": "settings of the pod\n",
        "/var/www/app/js/config.js": "flags of the image\n",
        "/var/www/app/js/main.js": "client of the image\n",
    }

    @unprivileged
    def test_the_settings_are_written_beside_the_files_of_the_image(self) -> None:
        _, done = self.start()
        self.assertEqual(
            (
                0,
                (
                    "settings of the pod\n"
                    "types of the image\n"
                    "client of the image\n"
                    "flags of the image\n"
                    f"uri {self.given['PENPOT_PUBLIC_URI']}\n"
                ),
            ),
            (done.returncode, done.stdout),
            done.stderr,
        )


class ScratchCase(StartCase):
    role = "web-app-penpot"
    command = (str(FIXTURES / "scratch.sh"),)
    files: ClassVar[dict[str, str]] = {
        "/opt/penpot/backend/run.sh": "start of the backend\n",
        "/opt/penpot/exporter/app.js": "start of the exporter\n",
    }

    @unprivileged
    def test_the_program_keeps_its_scratch_files_in_tmp(self) -> None:
        _, done = self.start()
        self.assertEqual((0, "ready\n"), (done.returncode, done.stdout), done.stderr)


class TestBackendRights(ScratchCase, unittest.TestCase):
    service = "backend"


class TestExporterRights(ScratchCase, unittest.TestCase):
    service = "exporter"


if __name__ == "__main__":
    unittest.main()
