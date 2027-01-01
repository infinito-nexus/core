# covers: roles/web-app-zammad/meta/services.yml roles/web-app-zammad/meta/volumes.yml roles/sys-svc-compose/files/shell/kubernetes/fill_volumes.sh tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-zammad/tests/integration/python/fixtures/**
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged

FIXTURES = Path(__file__).parent / "fixtures"


class TestInitRights(StartCase, unittest.TestCase):
    role = "web-app-zammad"
    service = "init"
    command = (str(FIXTURES / "rails.sh"),)
    files: ClassVar[dict[str, str]] = {"/opt/zammad/config.ru": "of the image\n"}

    @unprivileged
    def test_what_the_image_writes_at_its_start_is_open_to_the_user_of_the_pod(
        self,
    ) -> None:
        _, done = self.start()
        self.assertEqual(
            (0, "of the image\n"), (done.returncode, done.stdout), done.stderr
        )


class TestRailsserverRights(TestInitRights):
    service = "railsserver"


class TestWebsocketRights(TestInitRights):
    service = "websocket"


class TestSchedulerRights(TestInitRights):
    service = "scheduler"


class TestNginxRights(TestInitRights):
    service = "nginx"
    command = (str(FIXTURES / "nginx.sh"),)
    files: ClassVar[dict[str, str]] = {
        "/opt/zammad/bin/docker-entrypoint": "#!/bin/bash\n",
        "/opt/zammad/contrib/nginx/zammad.conf": "of the image\n",
        "/etc/nginx/sites-enabled/default": "of the package\n",
    }


class TestSearchRights(TestInitRights):
    service = "elasticsearch"
    command = (str(FIXTURES / "search.sh"),)
    files: ClassVar[dict[str, str]] = {
        "/usr/share/elasticsearch/config/jvm.options": "of the image\n"
    }


if __name__ == "__main__":
    unittest.main()
