# covers: roles/web-app-worldmonitor/meta/services.yml roles/web-app-worldmonitor/meta/volumes.yml tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py tests/integration/infrastructure/kubernetes/fixtures/write_files.sh
from __future__ import annotations

import unittest
from typing import ClassVar

from tests.integration.infrastructure.kubernetes import _start
from tests.utils.unprivileged import unprivileged


class TestApp(_start.StartCase, unittest.TestCase):
    role = "web-app-worldmonitor"
    service = "worldmonitor"
    command = (_start.WRITE_FILES, "/tmp/nginx.conf", "/tmp/supervisord.pid")
    files: ClassVar[dict[str, str]] = {"/tmp/keep": ""}

    @unprivileged
    def test_the_program_finds_a_place_for_its_temporary_files(self) -> None:
        _, done = self.start()
        self.assertEqual((done.returncode, done.stdout), (0, "started\n"), done.stderr)


class TestRelay(TestApp):
    service = "ais-relay"
    command = (_start.WRITE_FILES, "/tmp/oref-history-1.json")


class TestSeeder(TestApp):
    service = "seeder"
    command = (_start.WRITE_FILES, "/tmp/tmp.seeder")


if __name__ == "__main__":
    unittest.main()
