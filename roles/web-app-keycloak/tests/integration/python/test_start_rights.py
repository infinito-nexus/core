# covers: roles/web-app-keycloak/meta/services.yml roles/web-app-keycloak/templates/env.j2 tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-keycloak/tests/integration/python/fixtures/kc.sh
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged

FIXTURES = Path(__file__).parent / "fixtures"


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-keycloak"
    service = "keycloak"
    command = (str(FIXTURES / "kc.sh"),)
    env = "templates/env.j2"
    files: ClassVar[dict[str, str]] = {
        "/opt/keycloak/lib/quarkus/quarkus-application.dat": "the app of the image\n",
    }

    @unprivileged
    def test_the_pod_builds_keycloak_for_its_database_and_signs_in(self) -> None:
        _, done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "the app of the image\nbuilt for postgres\n")


if __name__ == "__main__":
    unittest.main()
