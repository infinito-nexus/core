# covers: roles/web-app-phpmyadmin/meta/services.yml roles/web-app-phpmyadmin/templates/env.j2 roles/web-app-phpmyadmin/templates/config.user.inc.php.j2 tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-phpmyadmin/tests/integration/python/fixtures/start.sh
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged

SHIPPED = "the settings of the image\n"


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-phpmyadmin"
    service = "phpmyadmin"
    command = (str(Path(__file__).parent / "fixtures" / "start.sh"),)
    env = "templates/env.j2"
    files: ClassVar[dict[str, str]] = {"/etc/phpmyadmin/config.inc.php": SHIPPED}

    @unprivileged
    def test_the_pod_starts_with_its_own_settings_beside_those_of_the_image(
        self,
    ) -> None:
        _, done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.startswith(SHIPPED), done.stdout)
        self.assertIn("$cfg['blowfish_secret']", done.stdout)


if __name__ == "__main__":
    unittest.main()
