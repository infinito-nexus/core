# covers: roles/web-app-yourls/meta/services.yml roles/web-app-yourls/meta/volumes.yml roles/web-app-yourls/files/Dockerfile roles/web-app-yourls/vars/main.yml tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-yourls/tests/integration/python/fixtures/start.sh
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-yourls"
    service = "yourls"
    command = (str(Path(__file__).parent / "fixtures" / "start.sh"),)
    files: ClassVar[dict[str, str]] = {
        "/usr/src/yourls/yourls-loader.php": "the code\n",
        "/usr/src/yourls/user/config-container.php": "its settings\n",
        "/var/www/html/user/cache.php": "the sign-on of the role\n",
    }

    @unprivileged
    def test_the_unpacked_code_keeps_the_sign_on_the_build_adds(self) -> None:
        _, done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "".join(self.files.values()))

    @unprivileged
    def test_the_folder_the_code_is_unpacked_into_belongs_to_the_pod(self) -> None:
        image, _ = self.start()
        variables = load_yaml(
            str(PROJECT_ROOT / "roles" / self.role / ROLE_FILE_VARS_MAIN)
        )
        self.assertNotIn(variables["YOURLS_DOCROOT"], image.rights)


if __name__ == "__main__":
    unittest.main()
