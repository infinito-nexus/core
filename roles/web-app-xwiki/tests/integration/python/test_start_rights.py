# covers: roles/web-app-xwiki/meta/services.yml roles/web-app-xwiki/meta/volumes.yml roles/web-app-xwiki/templates/env.j2 tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-xwiki/tests/integration/python/fixtures/start.sh
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged

WEB = "/usr/local/tomcat/webapps/ROOT/WEB-INF"


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-xwiki"
    service = "xwiki"
    command = (str(Path(__file__).parent / "fixtures" / "start.sh"),)
    env = "templates/env.j2"
    files: ClassVar[dict[str, str]] = {
        f"{WEB}/hibernate.cfg.xml": "database replacedatabase\n",
        f"{WEB}/xwiki.cfg": "# xwiki.superadmin=1\n",
        f"{WEB}/web.xml": "the filters of the image\n",
    }

    @unprivileged
    def test_the_settings_are_written_beside_the_files_of_the_image(self) -> None:
        _, done = self.start()
        self.assertEqual(
            (
                0,
                (
                    f"database {self.given['DB_DATABASE']}\n"
                    "xwiki.superadmin=1\n"
                    "the filters of the image\n"
                ),
            ),
            (done.returncode, done.stdout),
            done.stderr,
        )


if __name__ == "__main__":
    unittest.main()
