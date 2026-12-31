# covers: roles/web-app-n8n/meta/services.yml roles/web-app-n8n/meta/volumes.yml roles/web-app-n8n/templates/env.j2 tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-n8n/tests/integration/python/fixtures/start.sh
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged

PAGE = "the page of the image\n"


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-n8n"
    service = "n8n"
    command = (str(Path(__file__).parent / "fixtures" / "start.sh"),)
    env = "templates/env.j2"
    files: ClassVar[dict[str, str]] = {"/usr/local/lib/n8n-ui/index.html": PAGE}

    @unprivileged
    def test_the_pod_serves_the_page_it_prepared_at_its_start(self) -> None:
        _, done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, PAGE)


if __name__ == "__main__":
    unittest.main()
