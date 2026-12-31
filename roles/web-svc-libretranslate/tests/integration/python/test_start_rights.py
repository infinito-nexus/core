# covers: roles/web-svc-libretranslate/meta/services.yml roles/web-svc-libretranslate/meta/volumes.yml tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py tests/integration/infrastructure/kubernetes/fixtures/write_files.sh
from __future__ import annotations

import unittest
from typing import ClassVar

from tests.integration.infrastructure.kubernetes import _start
from tests.utils.unprivileged import unprivileged


class TestStartRights(_start.StartCase, unittest.TestCase):
    role = "web-svc-libretranslate"
    service = "libretranslate"
    command = (_start.WRITE_FILES, "/run/nginx.pid", "/var/cache/nginx/client_temp")
    files: ClassVar[dict[str, str]] = {"/run/keep": "", "/var/cache/nginx/keep": ""}

    @unprivileged
    def test_nginx_finds_a_place_for_its_process_id_and_long_requests(self) -> None:
        _, done = self.start()
        self.assertEqual((done.returncode, done.stdout), (0, "started\n"), done.stderr)


if __name__ == "__main__":
    unittest.main()
