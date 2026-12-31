# covers: roles/web-app-weblate/meta/services.yml roles/web-app-weblate/meta/volumes.yml roles/sys-svc-compose/files/shell/kubernetes/fill_volumes.sh tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-weblate/tests/integration/python/fixtures/start.sh
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged


class TestWebRights(StartCase, unittest.TestCase):
    role = "web-app-weblate"
    service = "weblate"
    command = (str(Path(__file__).parent / "fixtures" / "start.sh"),)
    files: ClassVar[dict[str, str]] = {
        "/app/data/python/customize/models.py": "settings of the image\n",
    }

    @unprivileged
    def test_the_start_program_writes_beside_the_files_of_the_image(self) -> None:
        _, done = self.start()
        self.assertEqual(
            (0, "settings of the image\n"), (done.returncode, done.stdout), done.stderr
        )


class TestBeatRights(TestWebRights):
    service = "beat"


class TestWorkerRights(TestWebRights):
    service = "worker"


if __name__ == "__main__":
    unittest.main()
