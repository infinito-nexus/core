# covers: roles/web-app-jira/meta/services.yml roles/web-app-jira/meta/volumes.yml roles/web-app-jira/templates/env.j2 roles/sys-svc-compose/files/shell/kubernetes/fill_volumes.sh tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-jira/tests/integration/python/fixtures/start.sh
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged

CONF = "/opt/atlassian/jira/conf"


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-jira"
    service = "jira"
    command = (str(Path(__file__).parent / "fixtures" / "start.sh"),)
    env = "templates/env.j2"
    files: ClassVar[dict[str, str]] = {
        f"{CONF}/server.xml": "no proxy\n",
        f"{CONF}/web.xml": "the servlets of the image\n",
    }

    @unprivileged
    def test_the_settings_are_written_beside_the_files_of_the_image(self) -> None:
        _, done = self.start()
        self.assertEqual(
            (
                0,
                f"proxy {self.given['ATL_PROXY_NAME']}\nthe servlets of the image\n",
            ),
            (done.returncode, done.stdout),
            done.stderr,
        )


if __name__ == "__main__":
    unittest.main()
