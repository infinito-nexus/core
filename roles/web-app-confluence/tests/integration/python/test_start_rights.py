# covers: roles/web-app-confluence/meta/services.yml roles/web-app-confluence/meta/volumes.yml roles/web-app-confluence/templates/env.j2 roles/sys-svc-compose/files/shell/kubernetes/fill_volumes.sh tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-confluence/tests/integration/python/fixtures/start.sh
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged

INSTALL = "/opt/atlassian/confluence"
CLASSES = f"{INSTALL}/confluence/WEB-INF/classes"


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-confluence"
    service = "confluence"
    command = (str(Path(__file__).parent / "fixtures" / "start.sh"),)
    env = "templates/env.j2"
    files: ClassVar[dict[str, str]] = {
        f"{INSTALL}/conf/server.xml": "no proxy\n",
        f"{INSTALL}/conf/web.xml": "the servlets of the image\n",
        f"{CLASSES}/confluence-init.properties": "no home\n",
        f"{CLASSES}/log4j.properties": "the log levels of the image\n",
    }

    @unprivileged
    def test_the_settings_are_written_beside_the_files_of_the_image(self) -> None:
        _, done = self.start()
        self.assertEqual(
            (
                0,
                (
                    f"proxy {self.given['ATL_PROXY_NAME']}\n"
                    "the servlets of the image\n"
                    f"home {self.given['CONFLUENCE_HOME']}\n"
                    "the log levels of the image\n"
                ),
            ),
            (done.returncode, done.stdout),
            done.stderr,
        )


if __name__ == "__main__":
    unittest.main()
