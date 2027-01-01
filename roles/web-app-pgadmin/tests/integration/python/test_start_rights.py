# covers: roles/web-app-pgadmin/meta/services.yml roles/web-app-pgadmin/meta/volumes.yml roles/web-app-pgadmin/templates/env.j2 tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-pgadmin/tests/integration/python/fixtures/start.sh roles/web-app-pgadmin/tests/integration/python/fixtures/enter.sh
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

FIXTURES = Path(__file__).parent / "fixtures"


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-pgadmin"
    service = "pgadmin"
    command = (str(FIXTURES / "start.sh"),)
    env = "templates/env.j2"
    files: ClassVar[dict[str, str]] = {"/pgadmin4/config_distro.py": ""}

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        (cls.given["DEFAULT_CONFIG"],) = cls.files

    @unprivileged
    def test_the_pod_listens_on_the_port_the_service_forwards_to(self) -> None:
        services = load_yaml(
            str(PROJECT_ROOT / "roles" / self.role / ROLE_FILE_META_SERVICES)
        )
        port = services[self.service]["ports"]["internal"]["http"]
        _, done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, f"listens on {port}\n")

    @unprivileged
    def test_a_program_that_enters_the_pod_reads_the_settings_of_the_start(
        self,
    ) -> None:
        image, done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        entered = image.run((str(FIXTURES / "enter.sh"),), "/", self.given, None)
        self.assertEqual(
            entered.stdout,
            f"MFA_ENABLED = {self.given['PGADMIN_CONFIG_MFA_ENABLED']}\n",
            entered.stderr,
        )


if __name__ == "__main__":
    unittest.main()
