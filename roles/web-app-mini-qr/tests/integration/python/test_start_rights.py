# covers: roles/web-app-mini-qr/templates/compose.yml.j2 roles/web-app-mini-qr/meta/services.yml tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-mini-qr/tests/integration/python/fixtures/serve roles/web-app-mini-qr/tests/integration/python/fixtures/index.html
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._render import templated
from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.modes import KUBERNETES
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

FIXTURES = Path(__file__).parent / "fixtures"
SCRIPT = "app/dist/assets/index.js"


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-mini-qr"
    service = "mini-qr"
    folder = "/app"
    tools = FIXTURES
    files: ClassVar[dict[str, str]] = {
        "/app/dist/index.html": read_text(str(FIXTURES / "index.html")),
        f"/{SCRIPT}": "app\n",
    }

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        text = templated(cls.role, ROLE_FILE_TEMPL_COMPOSE, KUBERNETES)
        cls.command = load_yaml_str(text)["services"][cls.service]["command"]

    @unprivileged
    def test_the_pod_serves_the_page_of_the_image_without_its_tracker(self) -> None:
        image, done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("<title>Mini QR</title>", done.stdout)
        self.assertNotIn("clarity.ms", done.stdout)
        self.assertEqual(read_text(str(image.root / SCRIPT)), "app\n")


if __name__ == "__main__":
    unittest.main()
