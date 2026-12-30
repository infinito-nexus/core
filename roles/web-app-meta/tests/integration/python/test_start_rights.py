# covers: roles/web-app-meta/meta/services.yml roles/web-app-meta/meta/volumes.yml tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-meta/tests/integration/python/fixtures/start.sh
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-meta"
    service = "meta"
    command = (str(Path(__file__).parent / "fixtures" / "start.sh"),)
    files: ClassVar[dict[str, str]] = {
        "/etc/nginx/nginx.conf": "include /etc/nginx/mig-git.conf;\n",
        "/etc/nginx/mig-git.conf": "",
        "/etc/nginx/mig-github.conf": "",
        "/run/keep": "",
        "/tmp/keep": "",
        "/var/cache/nginx/keep": "",
    }

    @unprivileged
    def test_the_routes_written_at_the_start_stand_beside_the_files_of_the_image(
        self,
    ) -> None:
        _, done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            done.stdout.splitlines(),
            [
                "include /etc/nginx/mig-git.conf;",
                "location /git/ {}",
                "location /gh/ {}",
            ],
        )


if __name__ == "__main__":
    unittest.main()
