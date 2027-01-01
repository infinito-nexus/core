# covers: roles/web-app-flowise/meta/services.yml roles/web-app-flowise/meta/volumes.yml roles/web-app-flowise/templates/env.j2 roles/web-app-flowise/vars/main.yml tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-flowise/tests/integration/python/fixtures/start.sh
from __future__ import annotations

import unittest
from pathlib import Path

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-flowise"
    service = "flowise"
    command = (str(Path(__file__).parent / "fixtures" / "start.sh"),)
    env = "templates/env.j2"

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.given["DEFAULT_LOGS"] = "/opt/flowise/node_modules/flowise/logs"

    @unprivileged
    def test_the_pod_keeps_its_logs_outside_the_programs_of_the_image(self) -> None:
        _, done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "server is listening\n")


if __name__ == "__main__":
    unittest.main()
