# covers: roles/web-app-grafana/meta/services.yml roles/web-app-grafana/meta/volumes.yml tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-grafana/tests/integration/python/fixtures/start.sh
from __future__ import annotations

import unittest
from pathlib import Path

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-grafana"
    service = "grafana"
    command = (str(Path(__file__).parent / "fixtures" / "start.sh"),)

    @unprivileged
    def test_the_plugins_of_the_data_sources_find_a_place_for_their_socket(
        self,
    ) -> None:
        _, done = self.start()
        self.assertEqual(
            (done.returncode, done.stdout),
            (0, "prometheus plugin registered\n"),
            done.stderr,
        )


if __name__ == "__main__":
    unittest.main()
