# covers: roles/web-app-openbao/meta/services.yml roles/web-app-openbao/meta/volumes.yml roles/web-app-openbao/templates/env.j2 tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-openbao/tests/integration/python/fixtures/start.sh
from __future__ import annotations

import unittest
from pathlib import Path

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-openbao"
    service = "openbao"
    command = (str(Path(__file__).parent / "fixtures" / "start.sh"),)
    env = "templates/env.j2"

    @unprivileged
    def test_the_server_starts_without_a_change_of_owner(self) -> None:
        _, done = self.start()
        self.assertEqual(
            (done.returncode, done.stdout),
            (0, "OpenBao server started!\n"),
            done.stderr,
        )


if __name__ == "__main__":
    unittest.main()
