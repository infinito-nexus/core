# covers: roles/web-app-navigator/meta/services.yml roles/web-app-navigator/meta/volumes.yml tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-navigator/tests/integration/python/fixtures/start.sh
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-navigator"
    service = "infinito-navigator"
    command = (str(Path(__file__).parent / "fixtures" / "start.sh"),)
    files: ClassVar[dict[str, str]] = {"/app/static/css/custom.css": "body {}\n"}

    @unprivileged
    def test_the_colours_are_written_beside_the_styles_of_the_image(self) -> None:
        _, done = self.start()
        self.assertEqual(
            (done.returncode, done.stdout), (0, "body {}\n:root {}\n"), done.stderr
        )


if __name__ == "__main__":
    unittest.main()
